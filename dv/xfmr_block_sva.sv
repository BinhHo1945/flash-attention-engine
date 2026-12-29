// Purpose:
//   Check port-visible control timing, knownness and memory arbitration.
// Ports/Parameters:
//   clk is the sample clock. host/out are packed copies of section 3 pins.
//   PAR selects the latency formula. COUNT_ONLY selects mutation diagnostics.
// Operation:
//   Sample controls at posedge and reset clearance after the driven negedge.
//   Build response credits from accepted requests and keep read expectations
//   from observed host writes and previously observed status words.
`timescale 1ns / 1ps

// Preserve the vector serialization order at the checker boundary.
package xfmr_dv_pins;
    typedef struct packed {
        logic [2:0] op;
        logic [6:0] s;
        logic causal;
        logic [3:0] src_a, src_b, src_c, dst, wsel;
        logic [2:0] kb;
        logic [3:0] psel;
        logic [15:0] mult, mult_b;
        logic [5:0] shift;
        logic [9:0] gelu_b;
        logic [19:0] gelu_k;
    } cfg_t;

    typedef struct packed {
        logic rst_n, start;
        cfg_t cfg;
        logic t_wr_en;
        logic [9:0] t_wr_addr;
        logic [511:0] t_wr_data;
        logic w_wr_en;
        logic [9:0] w_wr_addr;
        logic [511:0] w_wr_data;
        logic p_wr_en;
        logic [9:0] p_wr_addr;
        logic [15:0] p_wr_gamma;
        logic [31:0] p_wr_bias;
        logic t_rd_en;
        logic [9:0] t_rd_addr;
        logic st_rd_en;
        logic [5:0] st_rd_addr;
    } host_t;

    typedef struct packed {
        logic busy, done, err;
        logic [511:0] tensor;
        logic [15:0] maximum;
        logic [21:0] sum;
    } outputs_t;

    typedef struct packed {
        logic busy, done, err;
        logic tensor_valid;
        logic [511:0] tensor;
        logic status_valid;
        logic [15:0] maximum;
        logic [21:0] sum;
    } expected_t;
endpackage

// Build a transaction observer exclusively from host and DUT pin samples.
module xfmr_block_sva #(
    parameter int PAR = 8,
    parameter bit COUNT_ONLY = 1'b0
)(
    input logic clk,
    input var xfmr_dv_pins::host_t host,
    input var xfmr_dv_pins::outputs_t out
);
    import xfmr_dv_pins::*;

    typedef struct packed {
        logic active;
        logic matching;
        logic collision;
        logic [511:0] word;
    } tensor_read_t;

    typedef struct packed {
        logic active;
        logic matching;
        logic [5:0] addr;
        logic [37:0] word;
    } status_read_t;

    int attempts [1:14] = '{default: 0};
    int failures [1:14] = '{default: 0};
    int edge_count = 0;
    int start_edge = 0;
    int run_seed = 0;
    string run_test = "checker";
    int remaining = 0;
    logic first_busy = 1'b0;
    logic complete = 1'b0;
    logic invalid_complete = 1'b0;
    logic in_reset = 1'b1;
    logic sample_reset = 1'b0;
    logic [1023:0] tensor_known = '0;
    logic [1023:0] tensor_fingerprint = '0;
    logic [63:0] status_known = '0;
    logic [63:0] status_fingerprint = '0;
    logic [63:0] pending_status_write = '0;
    logic [511:0] tensor_shadow [0:1023];
    logic [37:0] status_shadow [0:63];
    tensor_read_t next_tensor = '0;
    status_read_t next_status = '0;

    // Decode only normative section 8 validity checks.
    function automatic logic invalid(input cfg_t cfg);
        return cfg.op > 3'd4 || cfg.s === 7'd0 || cfg.s > 7'd64
            || (cfg.op === 3'd0 && (cfg.kb === 3'd0 || cfg.kb > 3'd4
                || int'(cfg.src_a) + int'(cfg.kb) > 16 || int'(cfg.wsel) + int'(cfg.kb) > 16))
            || (cfg.op === 3'd1 && (cfg.dst === cfg.src_b || cfg.dst === cfg.src_c));
    endfunction

    // Translate the accepted config to the number of expected busy samples.
    function automatic int busy_length(input cfg_t cfg);
        int result, valid_keys;
        case (cfg.op)
            3'd0: return int'(cfg.s) * (int'(cfg.kb) * (1 + 64 / PAR) + 2);
            3'd1: begin
                result = 0;
                for (int row = 0; row < int'(cfg.s); row++) begin
                    valid_keys = cfg.causal ? row + 1 : int'(cfg.s);
                    result += 40 + 4 * ((valid_keys + PAR - 1) / PAR);
                end
                return result;
            end
            3'd2: return 3 * int'(cfg.s);
            3'd3: return 62 * int'(cfg.s);
            3'd4: return 4 * int'(cfg.s);
            default: return 0;
        endcase
    endfunction

    // Use identical action blocks for live checking and mutation counting.
    task automatic fail(input int id, input string section, input string expectation);
        failures[id]++;
        if (!COUNT_ONLY) begin
            $display("[FAIL] A%02d test=%s seed=%0d par=%0d edge=%0d cycle=%0d spec=%s",
                     id, run_test, run_seed, PAR, edge_count, edge_count-start_edge, section);
            $display("  FAIL: expected=%s flags=%b%b%b", expectation, out.busy, out.done, out.err);
        end
    endtask

    // Include the same identity as the scoreboard without using DUT hierarchy.
    initial begin
        void'($value$plusargs("TEST=%s", run_test));
        void'($value$plusargs("SEED=%d", run_seed));
    end

    // Include reset in qualification explicitly so the reset tests cannot be vacuous.
    always @(negedge clk) begin
        #2ns;
        sample_reset = 1'b1;
        #1ps;
        sample_reset = 1'b0;
    end

    // Count antecedents before updating the transaction observer at the sample.
    always @(posedge clk) begin
        if (host.rst_n === 1'b0) begin
            attempts[1]++;
            attempts[14]++;
        end
        if (host.rst_n === 1'b1) begin
            attempts[2]++;
            attempts[3] += int'(first_busy);
            attempts[5] += int'(remaining > 0);
            attempts[6] += int'(complete);
            attempts[7] += int'(invalid_complete);
            attempts[8] += int'(!complete && !invalid_complete);
            attempts[10] += int'(in_reset);
            attempts[11] += int'(next_tensor.active);
            attempts[12] += int'(next_status.active);
            attempts[13] += int'(next_tensor.collision);
        end
        attempts[4]++;
        edge_count <= edge_count + 1;
    end

    // Count the asynchronous clearance sample separately from rising-edge checks.
    always @(posedge sample_reset) begin
        if (host.rst_n === 1'b0) attempts[9]++;
    end

    // Derive the next timing and memory expectations before the next sample.
    always @(posedge clk or negedge host.rst_n) begin
        if (host.rst_n === 1'b0) begin
            if (remaining > 0) begin
                tensor_known <= '0;
                tensor_fingerprint <= '0;
                status_known <= '0;
                status_fingerprint <= '0;
            end
            remaining <= 0;
            first_busy <= 1'b0;
            complete <= 1'b0;
            invalid_complete <= 1'b0;
            next_tensor <= '0;
            next_status <= '0;
            pending_status_write <= '0;
            in_reset <= 1'b1;
        end else begin
            in_reset <= 1'b0;
            first_busy <= 1'b0;
            complete <= 1'b0;
            invalid_complete <= 1'b0;
            next_tensor <= '0;
            next_status <= '0;

            // Learn a known status fingerprint only from a defined sampled response.
            if (next_status.active && !next_status.matching && !pending_status_write[next_status.addr]
                && !$isunknown({out.maximum, out.sum})) begin
                status_shadow[next_status.addr] <= {out.maximum, out.sum};
                status_fingerprint[next_status.addr] <= 1'b1;
            end

            if (remaining > 0) begin
                remaining <= remaining - 1;
                complete <= remaining === 1;
                if (remaining === 1) pending_status_write <= '0;
            end else if (host.start === 1'b1 && out.busy === 1'b0) begin
                start_edge <= edge_count;
                if (invalid(host.cfg)) begin
                    invalid_complete <= 1'b1;
                end else begin
                    remaining <= busy_length(host.cfg);
                    first_busy <= 1'b1;
                    for (int row = 0; row < int'(host.cfg.s); row++) begin
                        tensor_known[{host.cfg.dst, 6'(row)}] <= 1'b1;
                        tensor_fingerprint[{host.cfg.dst, 6'(row)}] <= 1'b0;
                        if (host.cfg.op === 3'd1) begin
                            status_known[row] <= 1'b1;
                            status_fingerprint[row] <= 1'b0;
                            pending_status_write[row] <= 1'b1;
                        end
                    end
                end
            end

            if (out.busy === 1'b0) begin
                // Read the old value before nonblocking shadow write updates.
                if (host.t_rd_en) begin
                    next_tensor.active <= tensor_known[host.t_rd_addr];
                    next_tensor.matching <= tensor_fingerprint[host.t_rd_addr];
                    next_tensor.word <= tensor_shadow[host.t_rd_addr];
                    next_tensor.collision <= tensor_fingerprint[host.t_rd_addr]
                        && host.t_wr_en && host.t_wr_addr === host.t_rd_addr;
                end
                if (host.st_rd_en) begin
                    next_status.active <= status_known[host.st_rd_addr];
                    next_status.matching <= status_fingerprint[host.st_rd_addr];
                    next_status.addr <= host.st_rd_addr;
                    next_status.word <= status_shadow[host.st_rd_addr];
                end
                if (host.t_wr_en) begin
                    // Idle writes also update the shadow on a rejected start.
                    tensor_known[host.t_wr_addr] <= 1'b1;
                    tensor_shadow[host.t_wr_addr] <= host.t_wr_data;
                    // A launch-cycle write can be superseded by a destination row.
                    tensor_fingerprint[host.t_wr_addr] <= !(host.start && !invalid(host.cfg)
                        && host.t_wr_addr[9:6] === host.cfg.dst
                        && {1'b0, host.t_wr_addr[5:0]} < host.cfg.s);
                end
            end
        end
    end

    // Assertions use pre-update sampled values and explicit reset qualification.
    A01: assert property (@(posedge clk) !host.rst_n |-> {out.busy, out.done, out.err} === 3'b000)
        else fail(1, "8", "reset flags 000");
    A02: assert property (@(posedge clk) disable iff (!host.rst_n)
        !(out.busy && out.done) && (!out.err || out.done))
        else fail(2, "7.2", "exclusive busy/done and err implies done");
    A03: assert property (@(posedge clk) disable iff (!host.rst_n)
        first_busy |-> {out.busy, out.done, out.err} === 3'b100)
        else fail(3, "7.2", "first busy sample 100");
    A04: assert property (@(posedge clk) !$isunknown({out.busy, out.done, out.err}))
        else fail(4, "3.2", "known control outputs");
    A05: assert property (@(posedge clk) disable iff (!host.rst_n)
        remaining > 0 |-> {out.busy, out.done, out.err} === 3'b100)
        else fail(5, "7.2", "busy interval 100");
    A06: assert property (@(posedge clk) disable iff (!host.rst_n)
        complete |-> {out.busy, out.done, out.err} === 3'b010)
        else fail(6, "7.2", "valid completion 010");
    A07: assert property (@(posedge clk) disable iff (!host.rst_n)
        invalid_complete |-> {out.busy, out.done, out.err} === 3'b011)
        else fail(7, "7.5", "invalid completion 011");
    A08: assert property (@(posedge clk) disable iff (!host.rst_n)
        (!complete && !invalid_complete) |-> {out.done, out.err} === 2'b00)
        else fail(8, "7.2", "no completion without credit");
    A09: assert property (@(posedge sample_reset) !host.rst_n |-> {out.busy, out.done, out.err} === 3'b000)
        else fail(9, "8", "asynchronous clearance before posedge");
    A10: assert property (@(posedge clk) disable iff (!host.rst_n)
        in_reset |-> {out.busy, out.done, out.err} === 3'b000)
        else fail(10, "8", "first released sample has no retained response");
    A11: assert property (@(posedge clk) disable iff (!host.rst_n)
        next_tensor.active |-> !$isunknown(out.tensor)
            && (!next_tensor.matching || out.tensor === next_tensor.word))
        else fail(11, "7.2", "known tensor response and matching host-write word");
    A12: assert property (@(posedge clk) disable iff (!host.rst_n)
        next_status.active |-> !$isunknown({out.maximum, out.sum})
            && (!next_status.matching || {out.maximum, out.sum} === next_status.word))
        else fail(12, "7.2", "known status response and matching preserved word");
    A13: assert property (@(posedge clk) disable iff (!host.rst_n)
        next_tensor.collision |-> out.tensor === next_tensor.word)
        else fail(13, "7.2", "same-address read returns pre-write tensor word");
    A14: assert property (@(posedge clk)
        !host.rst_n |-> {host.t_wr_en, host.w_wr_en, host.p_wr_en} === 3'b000)
        else fail(14, "8", "host write enables low in reset");

    // Emit per-assertion pass/fail counts for the independent regression report.
    task automatic report(output int total_failures);
        total_failures = 0;
        for (int id = 1; id <= 14; id++) begin
            $display("[INFO] SVA %0d A%02d %0d %0d %0d", COUNT_ONLY, id,
                     attempts[id], attempts[id] - failures[id], failures[id]);
            total_failures += failures[id];
        end
    endtask
endmodule
