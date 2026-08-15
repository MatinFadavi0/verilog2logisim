// HW5: single-cycle MIPS. Blocks reused from earlier homeworks:
//   memory (HW4 Q2) for instructions and data, regfile (HW4 Q1, plus R1..R31
//   outputs), alu (HW3's combinational part), divider (HW3/HW2).
// Fetch -> decode (control) -> execute (alu, divider) -> memory -> write back.
// Everything is one cycle except div, which holds the PC and InstDone low.

// ---- HW4 Q2 memory: 512 words, serial (JTAG) chain jin -> word 0 ... 511 -> jout ----
// 8 words on the serial chain: jin -> w[0] -> ... -> w[7] -> jout.
module bank8(input clk, input jen, input [31:0] jin, output [31:0] jout,
             input we, input [2:0] addr, input [31:0] din, output [31:0] dout);
  reg [31:0] w [0:7];
  integer k;
  always @(posedge clk)
    if (jen) begin
      for (k = 7; k > 0; k = k - 1) w[k] <= w[k-1];
      w[0] <= jin;
    end else if (we)
      w[addr] <= din;
  assign jout = w[7];
  assign dout = w[addr];
endmodule

// 64 words: eight bank8 chained; addr[5:3] picks the bank.
module bank64(input clk, input jen, input [31:0] jin, output [31:0] jout,
              input we, input [5:0] addr, input [31:0] din, output [31:0] dout);
  wire [32*9-1:0] chain;
  wire [32*8-1:0] q;
  assign chain[31:0] = jin;
  genvar i;
  generate
    for (i = 0; i < 8; i = i + 1) begin : b
      bank8 bank(.clk(clk), .jen(jen), .jin(chain[32*i +: 32]), .jout(chain[32*(i+1) +: 32]),
                 .we(we && addr[5:3] == i), .addr(addr[2:0]), .din(din), .dout(q[32*i +: 32]));
    end
  endgenerate
  assign jout = chain[32*8 +: 32];
  assign dout = q[32*addr[5:3] +: 32];
endmodule

// 512 words: eight bank64 chained; addr[8:6] picks the bank.
module memory(input clk, input jen, input [31:0] jin, output [31:0] jout,
              input we, input [8:0] addr, input [31:0] din, output [31:0] dout);
  wire [32*9-1:0] chain;
  wire [32*8-1:0] q;
  assign chain[31:0] = jin;
  genvar i;
  generate
    for (i = 0; i < 8; i = i + 1) begin : b
      bank64 bank(.clk(clk), .jen(jen), .jin(chain[32*i +: 32]), .jout(chain[32*(i+1) +: 32]),
                  .we(we && addr[8:6] == i), .addr(addr[5:0]), .din(din), .dout(q[32*i +: 32]));
    end
  endgenerate
  assign jout = chain[32*8 +: 32];
  assign dout = q[32*addr[8:6] +: 32];
endmodule

// ---- HW4 Q1 register file, with all registers visible for the judge ----
module regfile(input clk, input rst, input [4:0] ra, input [4:0] rb,
               output [31:0] a, output [31:0] b,
               input we, input [4:0] wa, input [31:0] wd,
               output [31:0] r1, r2, r3, r4, r5, r6, r7, r8, r9, r10, r11, r12, r13, r14, r15, r16,
               output [31:0] r17, r18, r19, r20, r21, r22, r23, r24, r25, r26, r27, r28, r29, r30, r31);
  reg [31:0] R [1:31];
  integer k;
  always @(posedge clk)
    if (rst) for (k = 1; k < 32; k = k + 1) R[k] <= 0;
    else if (we && wa != 0) R[wa] <= wd;
  assign a = ra == 0 ? 32'd0 : R[ra];
  assign b = rb == 0 ? 32'd0 : R[rb];
  assign {r1, r2, r3, r4, r5, r6, r7, r8} = {R[1], R[2], R[3], R[4], R[5], R[6], R[7], R[8]};
  assign {r9, r10, r11, r12, r13, r14, r15, r16} = {R[9], R[10], R[11], R[12], R[13], R[14], R[15], R[16]};
  assign {r17, r18, r19, r20, r21, r22, r23, r24} = {R[17], R[18], R[19], R[20], R[21], R[22], R[23], R[24]};
  assign {r25, r26, r27, r28, r29, r30, r31} = {R[25], R[26], R[27], R[28], R[29], R[30], R[31]};
endmodule

// ---- Restoring divider: 32 cycles; done is a one-cycle pulse ----
module divider(input clk, input start, input [31:0] dividend, input [31:0] divisor,
               output reg done, output [31:0] quotient, output [31:0] remainder);
  reg [31:0] r, q, d;
  reg [5:0] count;
  wire [32:0] diff = {r[30:0], q[31]} - {1'b0, d};
  always @(posedge clk)
    if (start) begin
      r <= 0; q <= dividend; d <= divisor; count <= 32; done <= 0;
    end else begin
      done <= count == 1;
      if (count != 0) begin
        count <= count - 1;
        if (diff[32]) {r, q} <= {r[30:0], q, 1'b0};
        else          {r, q} <= {diff[31:0], q[30:0], 1'b1};
      end
    end
  assign quotient = q;
  assign remainder = r;
endmodule

// ---- Shifts and rotate (64-bit result: SLL and SRA fill res_high) ----
module shifter(input [1:0] kind, input [31:0] a, input [4:0] sh, output reg [63:0] y);
  always @*
    case (kind)
      0: y = {32'd0, a} << sh;                                   // SLL
      1: y = {32'd0, a >> sh};                                   // SRL
      2: y = $signed({{32{a[31]}}, a}) >>> sh;                   // SRA
      3: y = {32'd0, (a >> sh) | (a << (6'd32 - {1'b0, sh}))};   // ROTR
    endcase
endmodule

// ---- HW3 ALU, combinational operations (codes as in HW3) ----
module alu(input [3:0] op, input [31:0] a, input [31:0] b, output reg [31:0] y);
  wire [63:0] shifted;
  shifter sh(.kind(op == 9 ? 2'd0 : op == 10 ? 2'd1 : 2'd2), .a(a), .sh(b[4:0]), .y(shifted));
  always @*
    case (op)
      0: y = a + b;                 // ADD
      1: y = a - b;                 // SUB
      4: y = a & b;                 // AND
      5: y = a | b;                 // OR
      6: y = a ^ b;                 // XOR
      13: y = {31'd0, a < b};       // set-less-than (unsigned, as the testbench)
      default: y = shifted[31:0];   // SLL 9, SRL 10, SRA 11
    endcase
endmodule

// ---- Decode: control signals from the opcode and funct fields ----
module control(input [5:0] op, input [5:0] fn,
               output reg [3:0] alu_op, output reg alu_imm, output reg alu_shamt,
               output reg reg_write, output reg dst_rt, output reg link,
               output reg mem_read, output reg mem_write,
               output reg jump, output reg jump_reg, output reg branch_ne,
               output reg div, output reg from_hi, output reg from_lo);
  always @* begin
    {alu_op, alu_imm, alu_shamt, reg_write, dst_rt, link, mem_read, mem_write} = 0;
    {jump, jump_reg, branch_ne, div, from_hi, from_lo} = 0;
    case (op)
      6'b000000: begin
        reg_write = 1;
        case (fn)
          6'b100000: alu_op = 0;                        // add
          6'b100010: alu_op = 1;                        // sub
          6'b100100: alu_op = 4;                        // and
          6'b100101: alu_op = 5;                        // or
          6'b100110: alu_op = 6;                        // xor
          6'b000100: alu_op = 9;                        // sllv
          6'b000110: alu_op = 10;                       // srl
          6'b000111: alu_op = 11;                       // sra
          6'b000000: begin alu_op = 9; alu_shamt = 1; end  // sll / nop
          6'b010000: from_hi = 1;                       // mfhi
          6'b010010: from_lo = 1;                       // mflo
          6'b011010: begin div = 1; reg_write = 0; end  // div
          6'b001000: begin jump_reg = 1; reg_write = 0; end  // jr
          default: reg_write = 0;
        endcase
      end
      6'b001000: begin alu_op = 0; alu_imm = 1; reg_write = 1; dst_rt = 1; end   // addi
      6'b001010: begin alu_op = 13; alu_imm = 1; reg_write = 1; dst_rt = 1; end  // slti
      6'b100011: begin mem_read = 1; reg_write = 1; dst_rt = 1; end              // lw
      6'b101011: mem_write = 1;                                                    // sw
      6'b000010: jump = 1;                                                         // j
      6'b000011: begin jump = 1; link = 1; reg_write = 1; end                     // jal
      6'b000101: branch_ne = 1;                                                    // bne / bnez
    endcase
  end
endmodule

module main(input clk, input rst, input Jen, input [31:0] Jin, output [31:0] Jout,
            output InstDone,
            output [31:0] R1, R2, R3, R4, R5, R6, R7, R8, R9, R10, R11, R12, R13, R14, R15,
            output [31:0] R16, R17, R18, R19, R20, R21, R22, R23, R24, R25, R26, R27, R28,
            output [31:0] R29, R30, R31);
  // ---- fetch ----
  reg [8:0] pc;
  wire [31:0] ir, chain;
  memory imem(.clk(clk), .jen(Jen), .jin(Jin), .jout(chain),
              .we(1'b0), .addr(pc), .din(32'd0), .dout(ir));

  // ---- decode ----
  wire [3:0] alu_op;
  wire alu_imm, alu_shamt, reg_write, dst_rt, link, mem_read, mem_write;
  wire jump, jump_reg, branch_ne, div, from_hi, from_lo;
  control ctl(.op(ir[31:26]), .fn(ir[5:0]), .alu_op(alu_op), .alu_imm(alu_imm),
              .alu_shamt(alu_shamt), .reg_write(reg_write), .dst_rt(dst_rt), .link(link),
              .mem_read(mem_read), .mem_write(mem_write), .jump(jump), .jump_reg(jump_reg),
              .branch_ne(branch_ne), .div(div), .from_hi(from_hi), .from_lo(from_lo));
  wire [31:0] rs_val, rt_val, wd;
  wire [31:0] imm = {{16{ir[15]}}, ir[15:0]};
  wire [4:0] dst = link ? 5'd31 : dst_rt ? ir[20:16] : ir[15:11];

  // ---- execute ----
  wire [31:0] alu_y, hi, lo;
  wire div_done;
  reg busy;   // a div is in progress
  alu alu(.op(alu_op), .a(alu_shamt ? rt_val : rs_val),
          .b(alu_shamt ? {27'd0, ir[10:6]} : alu_imm ? imm : rt_val), .y(alu_y));
  divider divu(.clk(clk), .start(div && !busy && !Jen), .dividend(rs_val), .divisor(rt_val),
               .done(div_done), .quotient(lo), .remainder(hi));

  // div: start the divider, hold this instruction until it pulses done.
  always @(posedge clk)
    if (rst) busy <= 0;
    else if (div && !busy && !Jen) busy <= 1;
    else if (div_done) busy <= 0;
  wire step = !Jen && !(div && !div_done);   // the current instruction completes now

  // ---- memory ----
  wire [8:0] addr = (rs_val + imm) >> 2;
  wire [31:0] load;
  memory dmem(.clk(clk), .jen(Jen), .jin(chain), .jout(Jout),
              .we(mem_write && step), .addr(addr), .din(rt_val), .dout(load));

  // ---- write back ----
  wire [8:0] pc1 = pc + 9'd1;
  assign wd = link ? {23'd0, pc1} : mem_read ? load : from_hi ? hi : from_lo ? lo : alu_y;
  regfile rf(.clk(clk), .rst(rst), .ra(ir[25:21]), .rb(ir[20:16]), .a(rs_val), .b(rt_val),
             .we(reg_write && step), .wa(dst), .wd(wd),
             .r1(R1), .r2(R2), .r3(R3), .r4(R4), .r5(R5), .r6(R6), .r7(R7), .r8(R8),
             .r9(R9), .r10(R10), .r11(R11), .r12(R12), .r13(R13), .r14(R14), .r15(R15),
             .r16(R16), .r17(R17), .r18(R18), .r19(R19), .r20(R20), .r21(R21), .r22(R22),
             .r23(R23), .r24(R24), .r25(R25), .r26(R26), .r27(R27), .r28(R28), .r29(R29),
             .r30(R30), .r31(R31));

  // ---- next PC ----
  wire [8:0] next = jump_reg ? rs_val[8:0]
                  : jump ? ir[8:0]
                  : branch_ne && rs_val != rt_val ? pc1 + imm[8:0]
                  : pc1;
  always @(posedge clk)
    if (rst) pc <= 0;
    else if (step) pc <= next;

  assign InstDone = !busy;
endmodule
