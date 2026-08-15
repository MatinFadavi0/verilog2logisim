module shift_neg(input clk, input rst, input din, output reg [3:0] q);
  always @(negedge clk or posedge rst)
    if (rst) q <= 4'b1010;
    else     q <= {q[2:0], din};
endmodule
