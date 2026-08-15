module main(input [31:0] a, input [31:0] b, input sub_notadd,
            output [31:0] s, output cout);
  wire [31:0] b_in = b ^ {32{sub_notadd}};
  assign {cout, s} = a + b_in + sub_notadd;
endmodule
