// HW1: 32-bit adder/subtractor
module main(input [31:0] a, input [31:0] b, input sub_notadd,
            output [31:0] s, output cout);
  assign {cout, s} = sub_notadd ? a + {1'b0, ~b} + 1 : a + b;
endmodule
