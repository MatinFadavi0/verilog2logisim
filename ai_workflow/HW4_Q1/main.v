// HW4 Q1: MIPS register file. 31 registers in an array ($0 is not stored:
// it always reads zero); writes on the rising edge, synchronous reset.
module main(input clk, input rst,
            input [4:0] Read0, input [4:0] Read1,
            input [4:0] Write, input [31:0] Data, input WriteReg,
            output [31:0] RegOut1, output [31:0] RegOut2);
  reg [31:0] R [1:31];
  integer k;
  always @(posedge clk)
    if (rst)
      for (k = 1; k < 32; k = k + 1) R[k] <= 0;
    else if (WriteReg && Write != 0)
      R[Write] <= Data;
  assign RegOut1 = Read0 == 0 ? 32'd0 : R[Read0];
  assign RegOut2 = Read1 == 0 ? 32'd0 : R[Read1];
endmodule
