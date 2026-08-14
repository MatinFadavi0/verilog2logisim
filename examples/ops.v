// Exercises every word-level mapping: arithmetic, compares, shifts, logic.
module ops(input [7:0] a, input [7:0] b, input [2:0] s, input [9:0] big,
           output [7:0] sum, output [7:0] diff, output [15:0] prod, output [7:0] neg,
           output lt_u, output lt_s, output ge_u, output le_s, output eq, output ne,
           output [7:0] shl, output [7:0] shr, output [7:0] sra, output [7:0] shl_wide,
           output [11:0] shl_grow, output [7:0] logic_o, output [6:0] shr7,
           output any, output all, output par, output lnot);
  assign sum = a + b;
  assign diff = a - b;
  assign prod = a * b;
  assign neg = -a;
  assign lt_u = a < b;
  assign lt_s = $signed(a) < $signed(b);
  assign ge_u = a >= b;
  assign le_s = $signed(a) <= $signed(b);
  assign eq = a == b;
  assign ne = a != b;
  assign shl = a << s;
  assign shr = a >> s;
  assign sra = $signed(a) >>> s;
  assign shl_wide = a << big;           // shift amount wider than needed
  assign shl_grow = a << b[3:0];        // result wider than input
  assign logic_o = (a & b) ^ ~(a | b) ^ (a ~^ b);
  assign shr7 = a[6:0] >> s;            // non power-of-two width
  assign any = |a;
  assign all = &a;
  assign par = ^a;
  assign lnot = !b;
endmodule
