// =============================================================================
// Purpose   : Top of the INT8 transformer block engine: GEMM, tiled attention
//             with online softmax, residual add, layer normalization and GELU.
// Parameters: PAR - keys per attention tile and columns per matrix-multiply
//                   cycle, 8 or 16 (default 8).
// Ports     : clk, rst_n          in  - clock, asynchronous active-low reset.
//             start               in  - start request.
//             cfg_op [2:0]        in  - 0 GEMM, 1 ATTN, 2 ADD, 3 LN, 4 GELU.
//             cfg_s [6:0]         in  - number of rows S, 1 to 64.
//             cfg_causal          in  - ATTN causal mask.
//             cfg_src_a/b/c [3:0] in  - source slots (ATTN: Q, K, V).
//             cfg_dst [3:0]       in  - destination slot.
//             cfg_wsel [3:0], cfg_kb [2:0]  in - GEMM weight slot and chunks.
//             cfg_psel [3:0]      in  - GEMM and LN parameter set.
//             cfg_mult, cfg_mult_b [15:0], cfg_shift [5:0]  in - rescaling.
//             cfg_gelu_b [9:0], cfg_gelu_k [19:0]           in - GELU.
//             busy, done, err     out - status.
//             t_wr_*, w_wr_*, p_wr_*  in - host writes: 512-bit tensor row,
//                                   512-bit weight column, gamma [15:0] and
//                                   bias [31:0]; address [9:0].
//             t_rd_en, t_rd_addr [9:0] in, t_rd_data [511:0] out - tensor read.
//             st_rd_en, st_rd_addr [5:0] in, st_rd_m [15:0], st_rd_l [21:0]
//                                   out - attention status read.
// Operation : One controller runs the selected operation row by row on shared
//             units: PAR dot-product units (GEMM and attention scores), the
//             online softmax state, a 64-lane vector unit, one square root and
//             one divider. done is raised in cycle T_end + 1, with T_end per
//             row: GEMM kb * (1 + 64/PAR) + 2, ATTN 40 + 4 * ceil(valid / PAR),
//             ADD 3, LN 62, GELU 4. Read data follows a request by one cycle.
// =============================================================================
module xfmr_block_top
  import xfmr_pkg::*;
#(
  parameter int PAR = 8
) (
  input  logic               clk,
  input  logic               rst_n,
  input  logic               start,
  input  logic [2:0]         cfg_op,
  input  logic [6:0]         cfg_s,
  input  logic               cfg_causal,
  input  logic [3:0]         cfg_src_a,
  input  logic [3:0]         cfg_src_b,
  input  logic [3:0]         cfg_src_c,
  input  logic [3:0]         cfg_dst,
  input  logic [3:0]         cfg_wsel,
  input  logic [2:0]         cfg_kb,
  input  logic [3:0]         cfg_psel,
  input  logic [15:0]        cfg_mult,
  input  logic [15:0]        cfg_mult_b,
  input  logic [5:0]         cfg_shift,
  input  logic [9:0]         cfg_gelu_b,
  input  logic [19:0]        cfg_gelu_k,
  output logic               busy,
  output logic               done,
  output logic               err,
  input  logic               t_wr_en,
  input  logic [9:0]         t_wr_addr,
  input  logic [511:0]       t_wr_data,
  input  logic               w_wr_en,
  input  logic [9:0]         w_wr_addr,
  input  logic [511:0]       w_wr_data,
  input  logic               p_wr_en,
  input  logic [9:0]         p_wr_addr,
  input  logic signed [15:0] p_wr_gamma,
  input  logic signed [31:0] p_wr_bias,
  input  logic               t_rd_en,
  input  logic [9:0]         t_rd_addr,
  output logic [511:0]       t_rd_data,
  input  logic               st_rd_en,
  input  logic [5:0]         st_rd_addr,
  output logic signed [15:0] st_rd_m,
  output logic [21:0]        st_rd_l
);

  cfg_t              cfg_in;
  // The sequencing fields of cfg are used inside the controller only.
  // verilator lint_off UNUSEDSIGNAL
  cfg_t              cfg;
  // verilator lint_on UNUSEDSIGNAL
  state_e            state;
  logic              eng_rd_en, eng_wr_en;
  logic [ADDR_W-1:0] eng_rd_addr, eng_wr_addr;
  logic [ROW_W-1:0]  eng_wr_data;
  logic [ROW_W-1:0]  mem_row;
  logic [PAR-1:0][ROW_W-1:0] w_tile;
  logic [PAR-1:0][DOT_W-1:0] dot;
  logic              w_rd_en;
  logic [ADDR_W-1:0] w_rd_addr;
  logic [5:0]        col;
  logic              first_chunk;
  logic [D-1:0][15:0] p_gamma;
  logic [D-1:0][31:0] p_bias;
  logic [RAD_W-1:0]  radicand;
  logic [ROOT_W-1:0] root_next;
  logic              sqrt_last, div_last;
  logic [RC_W-1:0]   quot;
  logic              div_start;
  logic              first_tile, upd;
  logic [PAR-1:0]    kmask, vmask;
  logic [5:0]        row;
  logic [E_W-1:0]    r;
  logic [PAR-1:0][E_W-1:0]   e;
  logic signed [X_W-1:0]     m;
  logic [L_W-1:0]    l_next;
  logic [PAR-1:0][ROW_W-1:0] t_tile, dot_b;
  logic [ROW_W-1:0]  row_q, dot_a;
  logic              attn_score;
  logic [DEN_W-1:0]  div_den;

  // Configuration ports gathered for the controller.
  assign cfg_in = '{op: cfg_op, s: cfg_s, causal: cfg_causal, src_a: cfg_src_a,
                    src_b: cfg_src_b, src_c: cfg_src_c, dst: cfg_dst,
                    wsel: cfg_wsel, kb: cfg_kb, psel: cfg_psel, mult: cfg_mult,
                    mult_b: cfg_mult_b, shift: cfg_shift, gelu_b: cfg_gelu_b,
                    gelu_k: cfg_gelu_k};

  xfmr_ctrl #(.PAR(PAR)) u_ctrl (
    .clk, .rst_n, .start, .cfg_in, .busy, .done, .err, .cfg, .state,
    .rd_en(eng_rd_en), .rd_addr(eng_rd_addr),
    .wr_en(eng_wr_en), .wr_addr(eng_wr_addr), .w_rd_en, .w_rd_addr, .col,
    .first_chunk, .first_tile, .kmask, .row, .sqrt_last, .div_last
  );

  // The engine owns the memory ports while busy; host requests are ignored
  // then (TIM-010) and take effect in every idle cycle (TIM-011).
  xfmr_bank_mem #(.PAR(PAR)) u_tmem (
    .clk     (clk),
    .wr_en   (busy ? eng_wr_en   : t_wr_en),
    .wr_addr (busy ? eng_wr_addr : t_wr_addr),
    .wr_data (busy ? eng_wr_data : t_wr_data),
    .rd_en   (busy ? eng_rd_en   : t_rd_en),
    .rd_addr (busy ? eng_rd_addr : t_rd_addr),
    .rd_row  (mem_row),
    .rd_tile (t_tile)
  );

  assign t_rd_data = mem_row;

  // The weight memory is read by column group only, never as a single row.
  // verilator lint_off PINCONNECTEMPTY
  xfmr_bank_mem #(.PAR(PAR)) u_wmem (
    .clk,
    .wr_en   (w_wr_en && !busy),
    .wr_addr (w_wr_addr),
    .wr_data (w_wr_data),
    .rd_en   (w_rd_en),
    .rd_addr (w_rd_addr),
    .rd_row  (),
    .rd_tile (w_tile)
  );
  // verilator lint_on PINCONNECTEMPTY

  xfmr_param_mem u_pmem (
    .clk,
    .wr_en    (p_wr_en && !busy),
    .wr_addr  (p_wr_addr),
    .wr_gamma (p_wr_gamma),
    .wr_bias  (p_wr_bias),
    .rd_set   (cfg.psel),
    .rd_gamma (p_gamma),
    .rd_bias  (p_bias)
  );

  // The dot-product units are shared: GEMM multiplies the tensor row by weight
  // columns, ATTN multiplies the query by the keys. Masked keys are zeroed
  // where they leave the memory (NUM-005).
  assign attn_score = (state == ST_ATT_P1);
  assign dot_a      = attn_score ? row_q : mem_row;

  always_comb begin
    for (int p = 0; p < PAR; p++) begin
      dot_b[p] = attn_score ? (kmask[p] ? t_tile[p] : '0) : w_tile[p];
    end
  end

  xfmr_dot_array #(.PAR(PAR)) u_dot (
    .a (dot_a), .b (dot_b), .dot
  );

  xfmr_softmax #(.PAR(PAR)) u_softmax (
    .clk, .rst_n, .state, .mult(cfg.mult), .shift(cfg.shift), .kmask,
    .score(dot), .upd, .r, .e, .vmask, .m, .l_next
  );

  // Status is written with the row (FUNC-025); host reads only when idle.
  xfmr_status_mem u_smem (
    .clk,
    .wr_en  (state == ST_ATT_WR),
    .wr_row (row),
    .wr_m   (m),
    .wr_l   (l_next),
    .rd_en  (st_rd_en && !busy),
    .rd_row (st_rd_addr),
    .rd_m   (st_rd_m),
    .rd_l   (st_rd_l)
  );

  xfmr_isqrt u_sqrt (
    .clk, .rst_n, .start(state == ST_LN_STAT), .radicand,
    .last(sqrt_last), .root_next
  );

  // LN loads the square root in its last cycle; ATTN loads l in the cycle of
  // the last tile update.
  assign div_start = sqrt_last || ((state == ST_ATT_DIV) && upd);
  assign div_den   = (state == ST_ATT_DIV) ? l_next : DEN_W'(root_next);

  xfmr_divider u_div (
    .clk, .rst_n, .start(div_start), .den(div_den), .last(div_last), .quot
  );

  xfmr_vec_unit #(.PAR(PAR)) u_vec (
    .clk, .state, .first_chunk, .first_tile, .v_tile(t_tile), .upd, .r, .e,
    .vmask, .row_q, .mult(cfg.mult), .mult_b(cfg.mult_b), .shift(cfg.shift),
    .gelu_b(cfg.gelu_b), .gelu_k(cfg.gelu_k), .mem_row, .col, .dot, .bias(p_bias),
    .gamma(p_gamma), .rc(quot), .radicand,
    .wr_data(eng_wr_data)
  );

endmodule
