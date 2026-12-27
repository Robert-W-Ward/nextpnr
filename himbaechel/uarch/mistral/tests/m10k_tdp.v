// Compile-only DE0-CV fixture. Serial inputs give every live input bit a
// distinct driver. Stimulus must exclude all mixed-port collisions on writes.
(* blackbox *)
module MISTRAL_M10K_TDP #(
    parameter CFG_ABITS = 10, CFG_DBITS = 10, parameter [10239:0] INIT = 0
) (
    (* clkbuf_sink *) input CLK1, CLK2,
    input A1EN, B1EN, A1WE, B1WE,
    input [9:0] A1ADDR, B1ADDR, A1DATA, B1DATA,
    output [9:0] A1Q, B1Q
);
endmodule

module top #(parameter ALWAYS_ON = 1) (
    input ca, cb, sa, sb, output reg qa, qb
);
    reg [28:0] a, b;
    always @(posedge ca) a <= {a[27:0], sa};
    always @(posedge cb) b <= {b[27:0], sb};

    function [10239:0] contents(input integer bank);
        integer i;
        begin
            for (i = 0; i < 1024; i = i + 1)
                contents[10*i +: 10] = (i*73 + (i >> 4) + bank*137) & 255;
        end
    endfunction

    wire [15:0] da, db;
    for (genvar i = 0; i < 2; i = i + 1) begin: bank
        wire [9:0] aq, bq;
        MISTRAL_M10K_TDP #(.CFG_ABITS(10), .CFG_DBITS(10), .INIT(ALWAYS_ON ? 10240'b0 : contents(i))) ram (
            .CLK1(ca), .CLK2(cb),
            .A1EN(ALWAYS_ON ? 1'b1 : a[28]), .B1EN(ALWAYS_ON ? 1'b1 : b[28]),
            .A1WE(a[26+i]), .B1WE(b[26+i]),
            .A1ADDR(a[9:0]), .B1ADDR(b[9:0]),
            .A1DATA({2'b00, a[10+8*i +: 8]}), .B1DATA({2'b00, b[10+8*i +: 8]}),
            .A1Q(aq), .B1Q(bq)
        );
        assign da[8*i +: 8] = aq[7:0];
        assign db[8*i +: 8] = bq[7:0];
    end
    always @(posedge ca) qa <= ^da;
    always @(posedge cb) qb <= ^db;
endmodule
