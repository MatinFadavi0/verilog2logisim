// HW4 Q1: 32 x 32-bit register file, $0 hardwired to zero, sync write/reset.
module main(input clk, input rst, input [4:0] Read0, input [4:0] Read1,
            input [4:0] Write, input [31:0] Data, input WriteReg,
            output [31:0] RegOut1, output [31:0] RegOut2);
  reg [31:0] R [1:31];
  integer i;
  always @(posedge clk)
    if (rst)
      for (i = 1; i < 32; i = i + 1) R[i] <= 0;
    else if (WriteReg && Write != 0)
      R[Write] <= Data;
  assign RegOut1 = Read0 == 0 ? 32'd0 : R[Read0];
  assign RegOut2 = Read1 == 0 ? 32'd0 : R[Read1];
endmodule
