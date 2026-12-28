// Offline placement and configuration test. Keep both /16 counters and
// sample them alongside LOCK in the 50 MHz reference domain.
module top(input wire CLOCK_50);
`ifdef P080
    localparam A = "80.0 MHz", B = "64.0 MHz";
`elsif TIED
    localparam A = "65 MHz", B = "25 MHz";
`else
    localparam A = "100.0 MHz", B = "75.0 MHz";
`endif
    wire [1:0] clocks;
    wire locked;
`ifdef TIED
    wire reset = 1'b0;
`else
    reg [4:0] reset_div = 0;
    always @(posedge CLOCK_50) reset_div <= reset_div + 1'b1;
    wire reset = reset_div[4];
`endif

    altera_pll #(
        .reference_clock_frequency("50.0 MHz"),
        .fractional_vco_multiplier("false"),
        .pll_type("General"), .pll_subtype("General"),
        .number_of_clocks(2), .operation_mode("direct"),
        .output_clock_frequency0(A), .phase_shift0("0 ps"), .duty_cycle0(50),
        .output_clock_frequency1(B), .phase_shift1("0 ps"), .duty_cycle1(50)
    ) pll (
        .refclk(CLOCK_50), .rst(reset), .outclk(clocks), .locked(locked)
    );

    reg [3:0] a = 0, b = 0;
    always @(posedge clocks[0]) a <= a + 1'b1;
    always @(posedge clocks[1]) b <= b + 1'b1;
    (* keep *) reg [2:0] meta, sample;
    always @(posedge CLOCK_50) begin
        meta <= {a[3], b[3], locked};
        sample <= meta;
    end
endmodule
