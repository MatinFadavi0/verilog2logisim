// HW3: ALU with iterative (32-cycle) multiply and divide.
// A new operation starts whenever {a, b, aluop} changes.
module main(input [31:0] a, input [31:0] b, input [3:0] aluop,
            input output_inverted, input output_inc, input clk, input rst,
            output [31:0] res_low, output [31:0] res_high, output done);
  localparam ADD = 0, SUB = 1, MUL = 2, DIV = 3, AND = 4, OR = 5, XOR = 6,
             CLO = 7, CLZ = 8, SLL = 9, SRL = 10, SRA = 11, ROTR = 12;

  // Iterative unit: hi:lo is the shared 64-bit work register.
  reg [31:0] hi, lo, opb;
  reg [5:0] count;
  reg [67:0] last;
  wire fresh = {a, b, aluop} != last;
  wire [32:0] diff = {hi[30:0], lo[31]} - {1'b0, opb};
  wire [32:0] acc = {1'b0, hi} + (lo[0] ? {1'b0, opb} : 33'd0);

  always @(posedge clk)
    if (rst || fresh) begin
      last <= {a, b, aluop};
      hi <= 0; lo <= a; opb <= b;
      count <= 32;
    end else if (count != 0) begin
      count <= count - 1;
      if (aluop == MUL)  // shift-add, multiplier in lo, product shifts in from the top
        {hi, lo} <= {acc, lo[31:1]};
      else if (aluop == DIV)  // restoring division: remainder in hi, quotient in lo
        {hi, lo} <= diff[32] ? {hi[30:0], lo, 1'b0} : {diff[31:0], lo[30:0], 1'b1};
    end

  function [5:0] lead(input [31:0] x, input one);
    integer i;
    begin
      lead = 0;
      for (i = 0; i < 32; i = i + 1)
        lead = (x[i] == one) ? lead + 1 : 0;
    end
  endfunction

  reg [63:0] r;
  always @* begin
    case (aluop)
      ADD:  r = {32'd0, a} + {32'd0, b};
      SUB:  r = {32'd0, a} - {32'd0, b};
      MUL, DIV: r = {hi, lo};
      AND:  r = {32'd0, a & b};
      OR:   r = {32'd0, a | b};
      XOR:  r = {32'd0, a ^ b};
      CLO:  r = {58'd0, lead(a, 1'b1)};
      CLZ:  r = {58'd0, lead(a, 1'b0)};
      SLL:  r = {32'd0, a} << b[4:0];
      SRL:  r = {32'd0, a >> b[4:0]};
      SRA:  r = $signed({{32{a[31]}}, a}) >>> b[4:0];
      ROTR: r = {32'd0, (a >> b[4:0]) | (a << (6'd32 - b[4:0]))};
      default: r = 0;
    endcase
  end

  assign {res_high, res_low} = (output_inverted ? ~r : r) + {63'd0, output_inc};
  assign done = !fresh && (count == 0 || (aluop != MUL && aluop != DIV));
endmodule
