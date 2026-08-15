// HW2 Q2: 32x32 unsigned multiplier in 16 cycles using carry-save adders.
// Each cycle adds two partial products (a*b[i], a*b[i+1]<<1) to a running
// sum/carry pair with two CSAs; after 16 cycles one adder resolves sum + carry.

// Carry-save adder: three numbers in, sum and (shifted) carry out.
module csa(input [63:0] x, input [63:0] y, input [63:0] z,
           output [63:0] s, output [63:0] c);
  assign s = x ^ y ^ z;
  assign c = ((x & y) | (y & z) | (z & x)) << 1;
endmodule

// Counts the 16 cycles; done is a one-cycle pulse when the product is ready.
module control(input clk, input rst_n, input start, output busy, output reg done);
  reg [4:0] count;
  assign busy = count != 0;
  always @(posedge clk)
    if (!rst_n) begin count <= 0; done <= 0; end
    else if (start) begin count <= 16; done <= 0; end
    else begin
      done <= count == 1;
      if (busy) count <= count - 1;
    end
endmodule

module main(input clk, input start, input rst_n, input [31:0] a, input [31:0] b,
            output done, output [31:0] res_hi, output [31:0] res_lo);
  reg [63:0] ma;          // multiplicand, shifted left 2 each cycle
  reg [31:0] mb;          // multiplier, shifted right 2 each cycle
  reg [63:0] sum, carry;  // carry-save accumulator
  wire busy;
  control ctl(.clk(clk), .rst_n(rst_n), .start(start), .busy(busy), .done(done));

  wire [63:0] p0 = mb[0] ? ma : 64'd0;
  wire [63:0] p1 = mb[1] ? ma << 1 : 64'd0;
  wire [63:0] s1, c1, s2, c2;
  csa csa1(.x(sum), .y(carry), .z(p0), .s(s1), .c(c1));
  csa csa2(.x(s1), .y(c1), .z(p1), .s(s2), .c(c2));

  always @(posedge clk)
    if (start) begin
      ma <= {32'd0, a}; mb <= b; sum <= 0; carry <= 0;
    end else if (busy) begin
      ma <= ma << 2; mb <= mb >> 2; sum <= s2; carry <= c2;
    end

  assign {res_hi, res_lo} = sum + carry;
endmodule
