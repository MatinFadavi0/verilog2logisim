// HW4 Q2: 512 x 32-bit memory with a scan chain. With Jen high every word
// shifts up one address, Jin enters at 0 and Jout shows the top word.
module main(input clk, input [8:0] Addr, input Wen, input [31:0] Din,
            output [31:0] Dout, input Jen, input [31:0] Jin, output [31:0] Jout);
  reg [31:0] M [0:511];
  integer i;
  always @(posedge clk)
    if (Jen) begin
      for (i = 511; i > 0; i = i - 1) M[i] <= M[i-1];
      M[0] <= Jin;
    end else if (Wen)
      M[Addr] <= Din;
  assign Dout = M[Addr];
  assign Jout = M[511];
endmodule
