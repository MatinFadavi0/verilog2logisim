module control(input clk, input load, output reg [1:0] step);
  always @(posedge clk)
    if (load) step <= 0;
    else if (step != 3) step <= step + 1;
endmodule

module main(input [31:0] in1, input load, input clk, output reg [31:0] out1);
  reg [31:0] r1, r2;
  wire [1:0] step;
  control ctl(.clk(clk), .load(load), .step(step));

  wire [31:0] x = r1 ^ r2;
  always @(posedge clk)
    if (load) r1 <= in1;
    else if (step == 1) r1 <= r1 << 1;

  always @(posedge clk)
    if (!load && step == 0) r2 <= r1;
    else if (!load && step == 2) r2 <= -x;

  always @(posedge clk)
    if (!load && step == 2) out1 <= -x;
endmodule
