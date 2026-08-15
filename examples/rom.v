// Constant tables: an initialised array and a case statement on constants
// (yosys turns both into ROMs, which become one multiplexer of constants).
module rom(input [3:0] a, input [2:0] op, output [7:0] y, output reg [3:0] code);
  reg [7:0] t [0:15];
  integer i;
  initial for (i = 0; i < 16; i = i + 1) t[i] = i * 13 + 7;
  assign y = t[a];
  always @*
    case (op)
      3'd0: code = 4'd5;
      3'd1: code = 4'd9;
      3'd3: code = 4'd12;
      3'd6: code = 4'd1;
      default: code = 4'd0;
    endcase
endmodule
