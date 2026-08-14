// Internal buses wider than Logisim's 64-bit limit (ports must fit in 64).
module wide(input clk, input [34:0] a, input [34:0] b,
            output [34:0] sum_hi, output [34:0] sum_lo, output [34:0] diff_hi,
            output eq, output lt, output lt_s, output [34:0] x_hi, output [34:0] r_hi);
  wire [69:0] p = {a, b}, q = {b, a};
  wire [69:0] sum = p + q, diff = p - q, x = a[0] ? p ^ q : p & q;
  reg [69:0] r;
  assign {sum_hi, sum_lo} = sum;
  assign diff_hi = diff[69:35];
  assign eq = p == {a, a};
  assign lt = p < q;
  assign lt_s = $signed(p) < $signed(q);
  assign x_hi = x[69:35];
  always @(posedge clk) r <= sum;
  assign r_hi = r[69:35];
endmodule
