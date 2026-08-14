// HW2 Q2: 32x32 unsigned multiplier, 16 cycles, two partial products per
// cycle summed with a carry-save adder into a (sum, carry) accumulator.
// done is a one-cycle pulse: Logisim's exported flip-flops update a delta after
// the clock edge, so the testbench would otherwise see a stale done=1 from the
// previous multiplication right after it raises start.
module main(input clk, input rst_n, input start, input [31:0] a, input [31:0] b,
            output done, output [31:0] res_hi, output [31:0] res_lo);
  reg [63:0] s, c, ma;
  reg [31:0] mb;
  reg [4:0] count;
  reg busy, fin;

  wire [63:0] p0 = mb[0] ? ma : 64'd0;
  wire [63:0] p1 = mb[1] ? ma << 1 : 64'd0;
  // 3:2 compressors: s + c + p0 -> (x, y); x + y + p1 -> (s', c')
  wire [63:0] x = s ^ c ^ p0;
  wire [63:0] y = ((s & c) | (s & p0) | (c & p0)) << 1;
  wire [63:0] s2 = x ^ y ^ p1;
  wire [63:0] c2 = ((x & y) | (x & p1) | (y & p1)) << 1;

  assign {res_hi, res_lo} = s + c;
  assign done = fin;

  always @(posedge clk)
    if (!rst_n) begin
      busy <= 0; fin <= 0;
    end else if (start) begin
      s <= 0; c <= 0; ma <= {32'd0, a}; mb <= b;
      count <= 16; busy <= 1; fin <= 0;
    end else begin
      fin <= 0;
      if (busy) begin
        s <= s2; c <= c2;
        ma <= ma << 2; mb <= mb >> 2;
        count <= count - 1;
        if (count == 1) begin busy <= 0; fin <= 1; end
      end
    end
endmodule
