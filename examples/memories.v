// Memories: a register file with reset, a 16-word RAM with a registered
// read, and a shift-register bank (constant-address reads and writes).
module memories(input clk, input rst, input we, input [3:0] wa, input [7:0] wd,
                input [3:0] ra, input [3:0] rb, input shift, input [7:0] sin,
                output [7:0] a, output [7:0] b, output reg [7:0] q, output [7:0] sout);
  reg [7:0] R [1:15];
  reg [7:0] M [0:15];
  reg [7:0] S [0:3];
  integer k;
  always @(posedge clk)
    if (rst) for (k = 1; k < 16; k = k + 1) R[k] <= 0;
    else if (we && wa != 0) R[wa] <= wd;
  assign a = ra == 0 ? 8'd0 : R[ra];
  assign b = rb == 0 ? 8'd0 : R[rb];

  always @(posedge clk) begin
    if (we) M[wa] <= wd ^ 8'h5a;
    q <= M[rb];
  end

  always @(posedge clk)
    if (shift) begin
      for (k = 3; k > 0; k = k - 1) S[k] <= S[k-1];
      S[0] <= sin;
    end else if (we) S[wa[1:0]] <= wd;
  assign sout = S[3] ^ S[ra[1:0]];
endmodule
