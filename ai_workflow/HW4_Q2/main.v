// HW4 Q2: 512-word (2048-byte) memory with a serial (JTAG) mode.
// Jen = 1: every word moves up one address and Jin enters at address 0.
// Jen = 0: normal memory (write Din at Addr when Wen, Dout = word at Addr).
// Jout is the last word. Built from 8-word banks: bank8 -> bank64 -> memory.

// 8 words on the serial chain: jin -> w[0] -> ... -> w[7] -> jout.
module bank8(input clk, input jen, input [31:0] jin, output [31:0] jout,
             input we, input [2:0] addr, input [31:0] din, output [31:0] dout);
  reg [31:0] w [0:7];
  integer k;
  always @(posedge clk)
    if (jen) begin
      for (k = 7; k > 0; k = k - 1) w[k] <= w[k-1];
      w[0] <= jin;
    end else if (we)
      w[addr] <= din;
  assign jout = w[7];
  assign dout = w[addr];
endmodule

// 64 words: eight bank8 chained; addr[5:3] picks the bank.
module bank64(input clk, input jen, input [31:0] jin, output [31:0] jout,
              input we, input [5:0] addr, input [31:0] din, output [31:0] dout);
  wire [32*9-1:0] chain;
  wire [32*8-1:0] q;
  assign chain[31:0] = jin;
  genvar i;
  generate
    for (i = 0; i < 8; i = i + 1) begin : b
      bank8 bank(.clk(clk), .jen(jen), .jin(chain[32*i +: 32]), .jout(chain[32*(i+1) +: 32]),
                 .we(we && addr[5:3] == i), .addr(addr[2:0]), .din(din), .dout(q[32*i +: 32]));
    end
  endgenerate
  assign jout = chain[32*8 +: 32];
  assign dout = q[32*addr[5:3] +: 32];
endmodule

// 512 words: eight bank64 chained; addr[8:6] picks the bank.
module memory(input clk, input jen, input [31:0] jin, output [31:0] jout,
              input we, input [8:0] addr, input [31:0] din, output [31:0] dout);
  wire [32*9-1:0] chain;
  wire [32*8-1:0] q;
  assign chain[31:0] = jin;
  genvar i;
  generate
    for (i = 0; i < 8; i = i + 1) begin : b
      bank64 bank(.clk(clk), .jen(jen), .jin(chain[32*i +: 32]), .jout(chain[32*(i+1) +: 32]),
                  .we(we && addr[8:6] == i), .addr(addr[5:0]), .din(din), .dout(q[32*i +: 32]));
    end
  endgenerate
  assign jout = chain[32*8 +: 32];
  assign dout = q[32*addr[8:6] +: 32];
endmodule

module main(input clk, input [31:0] Addr, input Wen, input [31:0] Din, output [31:0] Dout,
            input Jen, input [31:0] Jin, output [31:0] Jout);
  memory mem(.clk(clk), .jen(Jen), .jin(Jin), .jout(Jout),
             .we(Wen), .addr(Addr[8:0]), .din(Din), .dout(Dout));
endmodule
