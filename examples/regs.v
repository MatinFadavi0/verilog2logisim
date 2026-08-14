// Registers with enable, async reset to a nonzero value, negedge clocking.
module regs(input clk, input rst_n, input en, input [7:0] d,
            output reg [7:0] q_en, output reg [7:0] q_arst, output reg [3:0] q_neg);
  always @(posedge clk) if (en) q_en <= d;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) q_arst <= 8'hA5;
    else if (en) q_arst <= q_arst + d;
  always @(negedge clk) q_neg <= d[3:0] ^ q_neg;
endmodule
