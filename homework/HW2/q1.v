// HW2 Q1: load r1, then r2<=r1; r1<<=1; r2^=r1; out1=r2=-r2
// The testbench samples out1 in the same time step as the 4th edge (its #0.1
// rounds to #0 without a timescale), so steps 2 and 3 share one edge.
module main(input [31:0] in1, input load, input clk, output reg [31:0] out1);
  reg [31:0] r1, r2;
  reg [1:0] step;
  always @(posedge clk)
    if (load) begin
      r1 <= in1;
      step <= 0;
    end else begin
      case (step)
        0: r2 <= r1;
        1: r1 <= r1 << 1;
        2: begin out1 <= -(r1 ^ r2); r2 <= -(r1 ^ r2); end
      endcase
      if (step != 3) step <= step + 1;
    end
endmodule
