// =============================================================================
// Purpose   : Controller: accepts a start, checks the configuration, runs the
//             per-row schedule of the selected operation and drives busy, done
//             and err with the cycle timing of the specification.
// Parameters: PAR     - parallelism, 8 or 16.
// Ports     : clk, rst_n  in  - clock, asynchronous active-low reset.
//             start       in  - start request.
//             cfg_in      in  - configuration ports, sampled at accepted start.
//             busy        out - operation in progress.
//             done        out - one-cycle completion pulse.
//             err         out - invalid configuration, valid with done.
//             cfg         out - sampled configuration.
//             state       out - current phase.
//             rd_en/addr  out - tensor memory read of the engine.
//             wr_en/addr  out - tensor memory write of the engine.
//             w_rd_en/addr out - weight memory read (PAR columns).
//             col         out - column group being accumulated.
//             first_chunk out - the GEMM chunk in progress is the first.
//             sqrt_last, div_last in - final cycle of the iterative units.
//             first_tile  out - the key tile in progress is the first.
//             kmask       out - valid keys of the tile in progress.
//             row         out - current row i.
// Operation : A start is accepted whenever busy is 0, including the done cycle
//             (7.6). An invalid configuration answers done = err = 1 in the
//             next cycle and never raises busy (7.5). Cycle 1 is the first
//             phase of row 0; rows follow each other without gaps and done is
//             raised in cycle T_end + 1 (7.2).
//             ADD: 3 cycles per row. GELU: 4 cycles per row.
//             GEMM: kb * (1 + 64/PAR) + 2 cycles per row.
//             ATTN: 40 + 4 * ceil(valid / PAR) cycles per row: Q read, four
//             cycles per key tile, 38 cycles of last update and division,
//             one write.
//             LN: 62 cycles per row (read, statistics, 20 square root,
//             37 divide, z, gamma and bias, write).
// =============================================================================
module xfmr_ctrl
  import xfmr_pkg::*;
#(
  parameter int PAR = 8
) (
  input  logic              clk,
  input  logic              rst_n,
  input  logic              start,
  input  var cfg_t          cfg_in,
  output logic              busy,
  output logic              done,
  output logic              err,
  output cfg_t              cfg,
  output state_e            state,
  output logic              rd_en,
  output logic [ADDR_W-1:0] rd_addr,
  output logic              wr_en,
  output logic [ADDR_W-1:0] wr_addr,
  output logic              w_rd_en,
  output logic [ADDR_W-1:0] w_rd_addr,
  output logic [5:0]        col,
  output logic              first_chunk,
  input  logic              sqrt_last,
  input  logic              div_last,
  output logic              first_tile,
  output logic [PAR-1:0]    kmask,
  output logic [5:0]        row
);

  localparam int CG    = D / PAR;        // column groups per chunk
  localparam int COL_W = $clog2(CG);

  logic       accept;
  logic       cfg_bad;
  logic [5:0] row_q;       // current row i
  logic       row_end;     // last cycle of the current row
  logic       last_row;    // i == S - 1
  logic [KB_W-1:0]  chunk_q;   // GEMM input chunk j
  logic [COL_W-1:0] col_q;     // GEMM column group
  logic             last_col;
  logic             last_chunk;
  logic [6-$clog2(PAR):0] tile_q; // ATTN key tile
  logic [6:0]       valid;       // number of keys of the row (FUNC-021)
  logic [6:0]       tile_base;   // first key of the tile
  logic             last_tile;
  state_e     state_d;
  state_e     first_state; // first phase of the requested operation

  assign busy     = (state != ST_IDLE);
  assign accept   = start && !busy;
  assign last_row = (7'(row_q) + 7'd1 == cfg.s);
  assign last_col   = (col_q == COL_W'(CG - 1));
  assign last_chunk = (3'(chunk_q) + 3'd1 == cfg.kb);
  assign col        = 6'(col_q);
  assign first_chunk = (chunk_q == '0);
  assign row        = row_q;
  assign first_tile = (tile_q == '0);
  assign valid      = cfg.causal ? 7'(row_q) + 7'd1 : cfg.s;
  assign tile_base  = 7'(int'(tile_q) * PAR);
  assign last_tile  = (8'(tile_base) + 8'(PAR) >= 8'(valid));

  // Keys j >= valid are masked (FUNC-022).
  always_comb begin
    for (int j = 0; j < PAR; j++) kmask[j] = (8'(tile_base) + 8'(j)) < 8'(valid);
  end

  // Configuration check (ERR-001 to ERR-003).
  always_comb begin
    cfg_bad = (cfg_in.op > 3'(OP_GELU)) || (cfg_in.s == 7'd0) ||
              (cfg_in.s > 7'(D));
    if (cfg_in.op == 3'(OP_GEMM)) begin
      cfg_bad |= (cfg_in.kb == 3'd0) || (cfg_in.kb > 3'd4) ||
                 (5'(cfg_in.src_a) + 5'(cfg_in.kb) > 5'(SLOTS)) ||
                 (5'(cfg_in.wsel) + 5'(cfg_in.kb) > 5'(SLOTS));
    end
    if (cfg_in.op == 3'(OP_ATTN)) begin
      cfg_bad |= (cfg_in.dst == cfg_in.src_b) || (cfg_in.dst == cfg_in.src_c);
    end
  end

  // First phase of each operation.
  always_comb begin
    case (cfg_in.op)
      3'(OP_GEMM): first_state = ST_GEMM_RD;
      3'(OP_ATTN): first_state = ST_ATT_Q;
      3'(OP_ADD):  first_state = ST_ADD_A;
      3'(OP_LN):   first_state = ST_LN_RD;
      3'(OP_GELU): first_state = ST_GELU_RD;
      default:     first_state = ST_IDLE;
    endcase
  end

  // Next state and end-of-row detection.
  always_comb begin
    state_d = state;
    row_end = 1'b0;
    case (state)
      ST_IDLE:   if (accept && !cfg_bad) state_d = first_state;
      ST_ADD_A:  state_d = ST_ADD_B;
      ST_ADD_B:  state_d = ST_ADD_WR;
      ST_ADD_WR: begin
        row_end = 1'b1;
        state_d = last_row ? ST_IDLE : ST_ADD_A;
      end
      ST_GELU_RD:   state_d = ST_GELU_POLY;
      ST_GELU_POLY: state_d = ST_GELU_MUL;
      ST_GELU_MUL:  state_d = ST_GELU_WR;
      ST_GELU_WR: begin
        row_end = 1'b1;
        state_d = last_row ? ST_IDLE : ST_GELU_RD;
      end
      ST_ATT_Q:    state_d = ST_ATT_P0;
      ST_ATT_P0:   state_d = ST_ATT_P1;
      ST_ATT_P1:   state_d = ST_ATT_P2;
      ST_ATT_P2:   state_d = ST_ATT_P3;
      ST_ATT_P3:   state_d = last_tile ? ST_ATT_DIV : ST_ATT_P0;
      ST_ATT_DIV:  if (div_last) state_d = ST_ATT_WR;
      ST_ATT_WR: begin
        row_end = 1'b1;
        state_d = last_row ? ST_IDLE : ST_ATT_Q;
      end
      ST_GEMM_RD:  state_d = ST_GEMM_MAC;
      ST_GEMM_MAC: begin
        if (last_col) state_d = last_chunk ? ST_GEMM_MUL : ST_GEMM_RD;
      end
      ST_LN_RD:    state_d = ST_LN_STAT;
      ST_LN_STAT:  state_d = ST_LN_SQRT;
      ST_LN_SQRT:  if (sqrt_last) state_d = ST_LN_DIV;
      ST_LN_DIV:   if (div_last) state_d = ST_LN_Z;
      ST_LN_Z:     state_d = ST_LN_AFF;
      ST_LN_AFF:   state_d = ST_LN_WR;
      ST_LN_WR: begin
        row_end = 1'b1;
        state_d = last_row ? ST_IDLE : ST_LN_RD;
      end
      ST_GEMM_MUL: state_d = ST_GEMM_WR;
      ST_GEMM_WR: begin
        row_end = 1'b1;
        state_d = last_row ? ST_IDLE : ST_GEMM_RD;
      end
      default:   state_d = ST_IDLE;
    endcase
  end

  // Control registers with asynchronous reset (RST-001, RST-002).
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      state <= ST_IDLE;
      row_q <= '0;
      chunk_q <= '0;
      col_q   <= '0;
      tile_q  <= '0;
      done  <= 1'b0;
      err   <= 1'b0;
    end else begin
      state <= state_d;
      if (accept)       row_q <= '0;
      else if (row_end) row_q <= row_q + 6'd1;
      done <= (accept && cfg_bad) || (row_end && last_row);
      err  <= accept && cfg_bad;
      if (state == ST_ATT_P3) tile_q <= last_tile ? '0 : tile_q + 1'b1;
      if (state == ST_GEMM_MAC) begin
        col_q <= last_col ? '0 : col_q + COL_W'(1);
        if (last_col) chunk_q <= last_chunk ? '0 : chunk_q + KB_W'(1);
      end
    end
  end

  // Configuration is sampled only at an accepted start (TIM-008).
  always_ff @(posedge clk) begin
    if (accept) cfg <= cfg_in;
  end

  // Tensor memory requests of the current phase.
  always_comb begin
    rd_en   = 1'b0;
    rd_addr = {cfg.src_a, row_q};
    wr_en   = 1'b0;
    wr_addr = {cfg.dst, row_q};
    case (state)
      ST_ADD_A:  rd_en = 1'b1;
      ST_ADD_B: begin
        rd_en   = 1'b1;
        rd_addr = {cfg.src_b, row_q};
      end
      ST_ADD_WR: wr_en = 1'b1;
      ST_GELU_RD: rd_en = 1'b1;
      ST_GELU_WR: wr_en = 1'b1;
      ST_GEMM_RD: begin
        rd_en   = 1'b1;
        rd_addr = {cfg.src_a + 4'(chunk_q), row_q};
      end
      ST_GEMM_WR: wr_en = 1'b1;
      ST_LN_RD:   rd_en = 1'b1;
      ST_LN_WR:   wr_en = 1'b1;
      ST_ATT_Q:   rd_en = 1'b1;
      ST_ATT_P0: begin
        rd_en   = 1'b1;
        rd_addr = {cfg.src_b, tile_base[5:0]};
      end
      ST_ATT_P1: begin
        rd_en   = 1'b1;
        rd_addr = {cfg.src_c, tile_base[5:0]};
      end
      ST_ATT_WR:  wr_en = 1'b1;
      default: ;
    endcase
  end

  // Weight columns are requested one cycle before they are multiplied.
  always_comb begin
    w_rd_en   = (state == ST_GEMM_RD) || ((state == ST_GEMM_MAC) && !last_col);
    w_rd_addr = {cfg.wsel + 4'(chunk_q),
                 (state == ST_GEMM_RD) ? 6'd0 : 6'((int'(col_q) + 1) * PAR)};
  end

endmodule
