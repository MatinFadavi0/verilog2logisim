// HW3: ALU. MUL and DIV use the sequential units from HW2 (CSA multiplier,
// restoring divider); everything else is combinational. A new MUL/DIV starts
// in the first cycle its inputs appear.

// ---- HW2 multiplier: 16 cycles, two partial products per cycle via CSAs ----
// Carry-save adder: three numbers in, sum and (shifted) carry out.
module csa(input [63:0] x, input [63:0] y, input [63:0] z,
           output [63:0] s, output [63:0] c);
  assign s = x ^ y ^ z;
  assign c = ((x & y) | (y & z) | (z & x)) << 1;
endmodule

// Counts the 16 cycles; done is a one-cycle pulse when the product is ready.
module mul_control(input clk, input rst_n, input start, output busy, output reg done);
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

module multiplier(input clk, input start, input rst_n, input [31:0] a, input [31:0] b,
            output done, output [31:0] res_hi, output [31:0] res_lo);
  reg [63:0] ma;          // multiplicand, shifted left 2 each cycle
  reg [31:0] mb;          // multiplier, shifted right 2 each cycle
  reg [63:0] sum, carry;  // carry-save accumulator
  wire busy;
  mul_control ctl(.clk(clk), .rst_n(rst_n), .start(start), .busy(busy), .done(done));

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

// ---- Restoring divider: 32 cycles; done is a one-cycle pulse ----
module divider(input clk, input start, input [31:0] dividend, input [31:0] divisor,
               output reg done, output [31:0] quotient, output [31:0] remainder);
  reg [31:0] r, q, d;
  reg [5:0] count;
  wire [32:0] diff = {r[30:0], q[31]} - {1'b0, d};
  always @(posedge clk)
    if (start) begin
      r <= 0; q <= dividend; d <= divisor; count <= 32; done <= 0;
    end else begin
      done <= count == 1;
      if (count != 0) begin
        count <= count - 1;
        if (diff[32]) {r, q} <= {r[30:0], q, 1'b0};
        else          {r, q} <= {diff[31:0], q[30:0], 1'b1};
      end
    end
  assign quotient = q;
  assign remainder = r;
endmodule

// ---- Count leading zeros by halving: 16, 8, 4, 2, 1 ----
module clz(input [31:0] x, output [5:0] n);
  wire z16 = x[31:16] == 0;  wire [31:0] x1 = z16 ? x << 16 : x;
  wire z8  = x1[31:24] == 0; wire [31:0] x2 = z8 ? x1 << 8 : x1;
  wire z4  = x2[31:28] == 0; wire [31:0] x3 = z4 ? x2 << 4 : x2;
  wire z2  = x3[31:30] == 0; wire [31:0] x4 = z2 ? x3 << 2 : x3;
  wire z1  = !x4[31];
  assign n = x == 0 ? 6'd32 : {1'b0, z16, z8, z4, z2, z1};
endmodule

// ---- All four shifts of a by b[4:0] (64-bit: SLL and SRA fill the high word) ----
module shifter(input [31:0] a, input [4:0] sh,
               output [63:0] sll, output [63:0] srl, output [63:0] sra, output [63:0] rotr);
  assign sll = {32'd0, a} << sh;
  assign srl = {32'd0, a >> sh};
  assign sra = $signed({{32{a[31]}}, a}) >>> sh;
  assign rotr = {32'd0, (a >> sh) | (a << (6'd32 - {1'b0, sh}))};
endmodule

// ---- Control: start MUL/DIV when a new operation or new operands arrive,
//      and done (1 for combinational operations) ----
module control(input clk, input rst, input [31:0] a, input [31:0] b, input [3:0] aluop,
               input mul_done, input div_done,
               output start_mul, output start_div, output done);
  reg [31:0] last_a, last_b;
  reg [3:0] last_op;
  always @(posedge clk) begin
    last_a <= a;
    last_b <= b;
    last_op <= rst ? 4'd15 : aluop;
  end
  wire fresh = a != last_a || b != last_b || aluop != last_op;
  wire is_mul = aluop == 2, is_div = aluop == 3;
  assign start_mul = is_mul && fresh;
  assign start_div = is_div && fresh;

  reg finished;
  always @(posedge clk)
    if (start_mul || start_div) finished <= 0;
    else if (mul_done || div_done) finished <= 1;
  assign done = is_mul || is_div ? finished : 1'b1;
endmodule

module main(input [31:0] a, input [31:0] b, input [3:0] aluop,
            input output_inverted, input output_inc, input clk, input rst,
            output [31:0] res_low, output [31:0] res_high, output done);
  // ---- control ----
  wire start_mul, start_div, mul_done, div_done;
  control ctl(.clk(clk), .rst(rst), .a(a), .b(b), .aluop(aluop),
              .mul_done(mul_done), .div_done(div_done),
              .start_mul(start_mul), .start_div(start_div), .done(done));

  // ---- one unit per operation ----
  wire [31:0] mul_hi, mul_lo, quo, rem;
  multiplier mul(.clk(clk), .start(start_mul), .rst_n(!rst), .a(a), .b(b),
                 .done(mul_done), .res_hi(mul_hi), .res_lo(mul_lo));
  divider div(.clk(clk), .start(start_div), .dividend(a), .divisor(b),
              .done(div_done), .quotient(quo), .remainder(rem));
  wire [5:0] ones, zeros;
  clz clo_unit(.x(~a), .n(ones));
  clz clz_unit(.x(a), .n(zeros));
  wire [63:0] sll, srl, sra, rotr;
  shifter shift(.a(a), .sh(b[4:0]), .sll(sll), .srl(srl), .sra(sra), .rotr(rotr));

  // ---- pick the result by aluop ----
  reg [63:0] r;
  always @*
    case (aluop)
      0:  r = {32'd0, a} + {32'd0, b};      // ADD
      1:  r = {32'd0, a} - {32'd0, b};      // SUB
      2:  r = {mul_hi, mul_lo};             // MUL
      3:  r = {rem, quo};                   // DIV
      4:  r = {32'd0, a & b};               // AND
      5:  r = {32'd0, a | b};               // OR
      6:  r = {32'd0, a ^ b};               // XOR
      7:  r = {58'd0, ones};                // CLO
      8:  r = {58'd0, zeros};               // CLZ
      9:  r = sll;                          // SLL
      10: r = srl;                          // SRL
      11: r = sra;                          // SRA
      12: r = rotr;                         // ROTR
      default: r = 64'd0;
    endcase

  // ---- invert, then add output_inc ----
  wire [63:0] r_inv = output_inverted ? ~r : r;
  assign {res_high, res_low} = r_inv + {63'd0, output_inc};
endmodule
