// HW1: 32-bit adder/subtractor.
// Subtraction is a + ~b + 1: invert b with XOR gates and feed sub_notadd in as
// the carry, so one adder does both.
module main(input [31:0] a, input [31:0] b, input sub_notadd,
            output [31:0] s, output cout);
  wire [31:0] b_in = b ^ {32{sub_notadd}};
  assign {cout, s} = a + b_in + sub_notadd;
endmodule
