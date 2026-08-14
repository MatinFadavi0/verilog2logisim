// HW5: single-cycle MIPS subset. Instruction and data memories (512 words
// each) are loaded through one scan chain: Jin -> I[0..511] -> D[0..511].
module main(input clk, input rst, input Jen, input [31:0] Jin, output [31:0] Jout,
            output InstDone,
            output [31:0] R1, R2, R3, R4, R5, R6, R7, R8, R9, R10, R11, R12, R13, R14, R15,
            output [31:0] R16, R17, R18, R19, R20, R21, R22, R23, R24, R25, R26, R27, R28,
            output [31:0] R29, R30, R31);
  reg [31:0] I [0:511];
  reg [31:0] D [0:511];
  reg [31:0] R [1:31];
  reg [8:0] pc;
  integer k;

  wire [31:0] ir = I[pc];
  wire [5:0] op = ir[31:26], fn = ir[5:0];
  wire [4:0] rs = ir[25:21], rt = ir[20:16], rd = ir[15:11], sh = ir[10:6];
  wire [31:0] vs = rs == 0 ? 32'd0 : R[rs];
  wire [31:0] vt = rt == 0 ? 32'd0 : R[rt];
  wire [31:0] imm = {{16{ir[15]}}, ir[15:0]};
  wire [8:0] pc1 = pc + 9'd1;
  wire [8:0] addr = (vs + imm) >> 2;

  reg [31:0] res;
  reg [4:0] dst;
  reg [8:0] npc;
  reg wr, st;
  always @* begin
    res = 0; dst = 0; wr = 0; st = 0; npc = pc1;
    case (op)
      6'b000000: begin
        dst = rd; wr = 1;
        case (fn)
          6'b100000: res = vs + vt;
          6'b100010: res = vs - vt;
          6'b100100: res = vs & vt;
          6'b100101: res = vs | vt;
          6'b100110: res = vs ^ vt;
          6'b000100: res = vs << vt[4:0];
          6'b000110: res = vs >> vt[4:0];
          6'b000111: res = $signed(vs) >>> vt[4:0];
          6'b000000: res = vt << sh;
          6'b001000: begin wr = 0; npc = vs[8:0]; end
          default: wr = 0;
        endcase
      end
      6'b000011: begin dst = 31; wr = 1; res = {23'd0, pc1}; npc = ir[8:0]; end  // jal
      6'b001000: begin dst = rt; wr = 1; res = vs + imm; end                    // addi
      6'b101011: st = 1;                                                         // sw
      6'b100011: begin dst = rt; wr = 1; res = D[addr]; end                      // lw
      6'b000101: if (vs != vt) npc = pc1 + imm[8:0];                             // bne
      6'b001010: begin dst = rt; wr = 1; res = {31'd0, vs < imm}; end            // slti
      6'b000010: npc = ir[8:0];                                                  // j
    endcase
  end

  always @(posedge clk) begin
    if (Jen) begin
      for (k = 511; k > 0; k = k - 1) begin I[k] <= I[k-1]; D[k] <= D[k-1]; end
      I[0] <= Jin;
      D[0] <= I[511];
    end else if (st)
      D[addr] <= vt;
    if (rst) begin
      pc <= 0;
      for (k = 1; k < 32; k = k + 1) R[k] <= 0;
    end else if (!Jen) begin
      pc <= npc;
      if (wr && dst != 0) R[dst] <= res;
    end
  end

  assign Jout = D[511];
  assign InstDone = 1'b1;
  assign {R1, R2, R3, R4, R5, R6, R7, R8, R9, R10} = {R[1], R[2], R[3], R[4], R[5], R[6], R[7], R[8], R[9], R[10]};
  assign {R11, R12, R13, R14, R15, R16, R17, R18, R19, R20} = {R[11], R[12], R[13], R[14], R[15], R[16], R[17], R[18], R[19], R[20]};
  assign {R21, R22, R23, R24, R25, R26, R27, R28, R29, R30, R31} = {R[21], R[22], R[23], R[24], R[25], R[26], R[27], R[28], R[29], R[30], R[31]};
endmodule
