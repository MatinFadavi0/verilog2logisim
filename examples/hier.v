// Hierarchy: a module used twice and a parameterised module used at two sizes.
module counter2(input clk, input rst, input en, output reg [1:0] q, output wrap);
  assign wrap = en && q == 2'd3;
  always @(posedge clk) if (rst) q <= 0; else if (en) q <= q + 1;
endmodule

module bank #(parameter W = 4) (input clk, input we, input [W-1:0] d, output reg [W-1:0] q);
  always @(posedge clk) if (we) q <= d;
endmodule

module hier(input clk, input rst, input en, input [7:0] d,
            output [3:0] count, output [3:0] narrow, output [7:0] big);
  wire w0, w1;
  counter2 lo(.clk(clk), .rst(rst), .en(en), .q(count[1:0]), .wrap(w0));
  counter2 hi(.clk(clk), .rst(rst), .en(w0), .q(count[3:2]), .wrap(w1));
  bank #(.W(4)) b4(.clk(clk), .we(w1), .d(d[3:0]), .q(narrow));
  bank #(.W(8)) b8(.clk(clk), .we(en), .d(d ^ {count, narrow}), .q(big));
endmodule
