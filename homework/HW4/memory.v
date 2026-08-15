// HW4 Q2: 512 x 32-bit memory with a scan chain. With Jen high every word
// shifts up one address, Jin enters at 0 and Jout shows the top word.
//
//   main = mem512 = 8 x bank64 = 64 x bank8 (8 registers each)

// 8 words with a scan chain (jin -> w[0] -> ... -> w[7] -> jout).
module bank8(input clk, input jen, input [31:0] jin, output [31:0] jout,
             input we, input [2:0] waddr, input [31:0] wdata,
             input [2:0] raddr, output [31:0] rdata);
  reg [31:0] w [0:7];
  integer k;
  always @(posedge clk)
    if (jen) begin
      for (k = 7; k > 0; k = k - 1) w[k] <= w[k-1];
      w[0] <= jin;
    end else if (we)
      w[waddr] <= wdata;
  assign jout = w[7];
  assign rdata = w[raddr];
endmodule

// 64 words: eight bank8 on one chain.
module bank64(input clk, input jen, input [31:0] jin, output [31:0] jout,
              input we, input [5:0] waddr, input [31:0] wdata,
              input [5:0] raddr, output [31:0] rdata);
  wire [32*9-1:0] chain;
  wire [32*8-1:0] rd;
  assign chain[31:0] = jin;
  genvar i;
  generate
    for (i = 0; i < 8; i = i + 1) begin : b
      bank8 bank(.clk(clk), .jen(jen), .jin(chain[32*i +: 32]), .jout(chain[32*(i+1) +: 32]),
                 .we(we && waddr[5:3] == i), .waddr(waddr[2:0]), .wdata(wdata),
                 .raddr(raddr[2:0]), .rdata(rd[32*i +: 32]));
    end
  endgenerate
  assign jout = chain[32*8 +: 32];
  assign rdata = rd[32*raddr[5:3] +: 32];
endmodule

// 512 words: eight bank64 on one chain.
module mem512(input clk, input jen, input [31:0] jin, output [31:0] jout,
              input we, input [8:0] waddr, input [31:0] wdata,
              input [8:0] raddr, output [31:0] rdata);
  wire [32*9-1:0] chain;
  wire [32*8-1:0] rd;
  assign chain[31:0] = jin;
  genvar i;
  generate
    for (i = 0; i < 8; i = i + 1) begin : b
      bank64 bank(.clk(clk), .jen(jen), .jin(chain[32*i +: 32]), .jout(chain[32*(i+1) +: 32]),
                  .we(we && waddr[8:6] == i), .waddr(waddr[5:0]), .wdata(wdata),
                  .raddr(raddr[5:0]), .rdata(rd[32*i +: 32]));
    end
  endgenerate
  assign jout = chain[32*8 +: 32];
  assign rdata = rd[32*raddr[8:6] +: 32];
endmodule

module main(input clk, input [8:0] Addr, input Wen, input [31:0] Din,
            output [31:0] Dout, input Jen, input [31:0] Jin, output [31:0] Jout);
  mem512 mem(.clk(clk), .jen(Jen), .jin(Jin), .jout(Jout),
             .we(Wen), .waddr(Addr), .wdata(Din), .raddr(Addr), .rdata(Dout));
endmodule
