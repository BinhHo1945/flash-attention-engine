// =============================================================================
// Purpose   : Status memory: (m, l) of each row of the last ATTN operations.
// Parameters: none.
// Ports     : clk     in  - clock.
//             wr_en   in  - write one entry (ATTN only, FUNC-026).
//             wr_row  in  - [5:0] row.
//             wr_m    in  - signed [15:0] running maximum.
//             wr_l    in  - [21:0] running sum.
//             rd_en   in  - host read request.
//             rd_row  in  - [5:0] row.
//             rd_m    out - signed [15:0], one cycle after rd_en.
//             rd_l    out - [21:0], one cycle after rd_en.
// Operation : One write port and one registered read port.
// =============================================================================
module xfmr_status_mem
  import xfmr_pkg::*;
(
  input  logic                  clk,
  input  logic                  wr_en,
  input  logic [5:0]            wr_row,
  input  logic signed [X_W-1:0] wr_m,
  input  logic [L_W-1:0]        wr_l,
  input  logic                  rd_en,
  input  logic [5:0]            rd_row,
  output logic signed [X_W-1:0] rd_m,
  output logic [L_W-1:0]        rd_l
);

  logic [X_W+L_W-1:0] mem [D];

  // RAM port registers; no reset on memory contents.
  always_ff @(posedge clk) begin
    if (wr_en) mem[wr_row] <= {wr_m, wr_l};
    if (rd_en) {rd_m, rd_l} <= mem[rd_row];
  end

endmodule
