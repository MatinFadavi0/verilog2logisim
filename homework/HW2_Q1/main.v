// HW2 Q1: load r1, then four micro-operations, one per clock:
//   0: r2 <= r1   1: r1 <= r1 << 1   2: r2 <= r1 ^ r2   3: out1 <= -r2, r2 <= -r2
// The testbench samples out1 in the same time step as the 4th edge after load,
// so step 3's value is computed from step 2's inputs and stored on the 3rd edge.

// Step counter: restarts on load, stops after the last step.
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
