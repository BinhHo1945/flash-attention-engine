// =============================================================================
// Purpose   : Banked 1024 x 512-bit memory, used as tensor memory ({slot, row})
//             and as weight memory ({wslot, n}).
// Parameters: PAR     - number of banks = rows returned by one tile read.
// Ports     : clk     in  - clock.
//             wr_en   in  - write one row.
//             wr_addr in  - [9:0] {slot, row}.
//             wr_data in  - [511:0] row data.
//             rd_en   in  - read request.
//             rd_addr in  - [9:0] {slot, row}.
//             rd_row  out - [511:0] row at rd_addr, one cycle after rd_en.
//             rd_tile out - PAR rows of the aligned group holding rd_addr.
// Operation : Word i (of the low address bits) is stored in bank (i % PAR), so that one read returns the
//             PAR consecutive keys (tensor) or columns (weight). Read data is held
//             until the next read. A read and a write of the same address at
//             the same edge return the previous content.
// =============================================================================
module xfmr_bank_mem
  import xfmr_pkg::*;
#(
  parameter int PAR = 8
) (
  input  logic                      clk,
  input  logic                      wr_en,
  input  logic [ADDR_W-1:0]         wr_addr,
  input  logic [ROW_W-1:0]          wr_data,
  input  logic                      rd_en,
  input  logic [ADDR_W-1:0]         rd_addr,
  output logic [ROW_W-1:0]          rd_row,
  output logic [PAR-1:0][ROW_W-1:0] rd_tile
);

  localparam int BANK_W = $clog2(PAR);
  localparam int WORDS  = (1 << ADDR_W) / PAR;

  logic [BANK_W-1:0] rd_bank_q;

  // One simple dual-port RAM per bank, read-first.
  for (genvar b = 0; b < PAR; b++) begin : g_bank
    logic [ROW_W-1:0] mem [WORDS];

    // RAM port registers; no reset on memory contents.
    always_ff @(posedge clk) begin
      if (wr_en && (wr_addr[BANK_W-1:0] == BANK_W'(b))) begin
        mem[wr_addr[ADDR_W-1:BANK_W]] <= wr_data;
      end
      if (rd_en) begin
        rd_tile[b] <= mem[rd_addr[ADDR_W-1:BANK_W]];
      end
    end
  end

  // Remember which bank holds the requested row.
  always_ff @(posedge clk) begin
    if (rd_en) rd_bank_q <= rd_addr[BANK_W-1:0];
  end

  assign rd_row = rd_tile[rd_bank_q];

endmodule
