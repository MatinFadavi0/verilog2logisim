// HW7: 5-stage pipelined MIPS (IF, ID, EX, MEM, WB).
// - Branches and jumps are resolved in ID and take effect after one delay slot.
// - Operands are forwarded into ID from EX, MEM and WB; a load followed by an
//   instruction that uses its result stalls one cycle.
// - div occupies EX until the divider finishes; the stages before it wait and
//   bubbles flow on to MEM.
// - InstDone is 1 when an instruction finished write-back on the last edge.
// Blocks reused from HW4/HW5: memory, regfile, alu, divider, control.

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

// ---- Forwarding: the newest value of register r in flight, else the register file ----
module forward(input [4:0] r, input [31:0] from_rf,
               input ex_w, input [4:0] ex_dst, input [31:0] ex_val,
               input mem_w, input [4:0] mem_dst, input [31:0] mem_val,
               input wb_w, input [4:0] wb_dst, input [31:0] wb_val,
               output [31:0] v);
  assign v = r == 0 ? 32'd0
           : ex_w && ex_dst == r ? ex_val
           : mem_w && mem_dst == r ? mem_val
           : wb_w && wb_dst == r ? wb_val
           : from_rf;
endmodule

module main(input clk, input rst, input Jen, input [31:0] Jin, output [31:0] Jout,
            output InstDone,
            output [31:0] R1, R2, R3, R4, R5, R6, R7, R8, R9, R10, R11, R12, R13, R14, R15,
            output [31:0] R16, R17, R18, R19, R20, R21, R22, R23, R24, R25, R26, R27, R28,
            output [31:0] R29, R30, R31);
  // ================= IF =================
  reg [8:0] pc;
  wire [31:0] if_ir, chain;
  memory imem(.clk(clk), .jen(Jen), .jin(Jin), .jout(chain),
              .we(1'b0), .addr(pc), .din(32'd0), .dout(if_ir));

  // IF/ID
  reg [31:0] id_ir;
  reg [8:0] id_pc;
  reg id_valid;

  // ================= ID =================
  wire [3:0] id_alu_op;
  wire id_alu_imm, id_alu_shamt, id_reg_write, id_dst_rt, id_link, id_mem_read, id_mem_write;
  wire id_jump, id_jump_reg, id_branch_ne, id_div, id_from_hi, id_from_lo;
  control ctl(.op(id_ir[31:26]), .fn(id_ir[5:0]), .alu_op(id_alu_op), .alu_imm(id_alu_imm),
              .alu_shamt(id_alu_shamt), .reg_write(id_reg_write), .dst_rt(id_dst_rt),
              .link(id_link), .mem_read(id_mem_read), .mem_write(id_mem_write),
              .jump(id_jump), .jump_reg(id_jump_reg), .branch_ne(id_branch_ne),
              .div(id_div), .from_hi(id_from_hi), .from_lo(id_from_lo));
  wire [4:0] id_rs = id_ir[25:21], id_rt = id_ir[20:16];
  wire [4:0] id_dst = id_link ? 5'd31 : id_dst_rt ? id_rt : id_ir[15:11];
  wire [31:0] id_imm = {{16{id_ir[15]}}, id_ir[15:0]};

  // later stages (declared here for forwarding)
  reg ex_valid, ex_reg_write, ex_mem_read, ex_mem_write, ex_div, ex_link, ex_from_hi, ex_from_lo;
  reg ex_alu_imm, ex_alu_shamt;
  reg [3:0] ex_alu_op;
  reg [4:0] ex_dst, ex_sh;
  reg [8:0] ex_pc1;
  reg [31:0] ex_a, ex_b, ex_imm;
  reg mem_valid, mem_reg_write, mem_mem_read, mem_mem_write;
  reg [4:0] mem_dst;
  reg [8:0] mem_addr;
  reg [31:0] mem_result, mem_store;
  reg wb_valid, wb_reg_write;
  reg [4:0] wb_dst;
  reg [31:0] wb_val;
  wire [31:0] ex_result, mem_val, rf_a, rf_b, rs_val, rt_val;

  wire wb_w = wb_valid && wb_reg_write;
  regfile rf(.clk(clk), .rst(rst), .ra(id_rs), .rb(id_rt), .a(rf_a), .b(rf_b),
             .we(wb_w && !Jen), .wa(wb_dst), .wd(wb_val),
             .r1(R1), .r2(R2), .r3(R3), .r4(R4), .r5(R5), .r6(R6), .r7(R7), .r8(R8),
             .r9(R9), .r10(R10), .r11(R11), .r12(R12), .r13(R13), .r14(R14), .r15(R15),
             .r16(R16), .r17(R17), .r18(R18), .r19(R19), .r20(R20), .r21(R21), .r22(R22),
             .r23(R23), .r24(R24), .r25(R25), .r26(R26), .r27(R27), .r28(R28), .r29(R29),
             .r30(R30), .r31(R31));

  // A load's value is only ready in MEM, so EX forwards only non-loads.
  wire ex_w = ex_valid && ex_reg_write && !ex_mem_read;
  wire mem_w = mem_valid && mem_reg_write;
  forward fa(.r(id_rs), .from_rf(rf_a), .ex_w(ex_w), .ex_dst(ex_dst), .ex_val(ex_result),
             .mem_w(mem_w), .mem_dst(mem_dst), .mem_val(mem_val),
             .wb_w(wb_w), .wb_dst(wb_dst), .wb_val(wb_val), .v(rs_val));
  forward fb(.r(id_rt), .from_rf(rf_b), .ex_w(ex_w), .ex_dst(ex_dst), .ex_val(ex_result),
             .mem_w(mem_w), .mem_dst(mem_dst), .mem_val(mem_val),
             .wb_w(wb_w), .wb_dst(wb_dst), .wb_val(wb_val), .v(rt_val));

  // Branch / jump decision (the instruction after it, the delay slot, still runs).
  wire [8:0] id_pc1 = id_pc + 9'd1;
  wire taken = id_valid && (id_jump || id_jump_reg || (id_branch_ne && rs_val != rt_val));
  wire [8:0] target = id_jump_reg ? rs_val[8:0] : id_jump ? id_ir[8:0] : id_pc1 + id_imm[8:0];

  // ================= EX =================
  wire [31:0] alu_y, hi, lo;
  wire div_done;
  reg div_busy;
  alu alu(.op(ex_alu_op), .a(ex_alu_shamt ? ex_b : ex_a),
          .b(ex_alu_shamt ? {27'd0, ex_sh} : ex_alu_imm ? ex_imm : ex_b), .y(alu_y));
  divider divu(.clk(clk), .start(ex_valid && ex_div && !div_busy && !Jen),
               .dividend(ex_a), .divisor(ex_b), .done(div_done), .quotient(lo), .remainder(hi));
  assign ex_result = ex_link ? {23'd0, ex_pc1} : ex_from_hi ? hi : ex_from_lo ? lo : alu_y;
  wire [8:0] ex_addr = (ex_a + ex_imm) >> 2;

  // ================= MEM =================
  wire [31:0] load;
  memory dmem(.clk(clk), .jen(Jen), .jin(chain), .jout(Jout),
              .we(mem_valid && mem_mem_write && !Jen), .addr(mem_addr), .din(mem_store), .dout(load));
  assign mem_val = mem_mem_read ? load : mem_result;

  // ================= hazards =================
  wire load_use = id_valid && ex_valid && ex_mem_read && ex_dst != 0
                  && (ex_dst == id_rs || ex_dst == id_rt);
  wire div_wait = ex_valid && ex_div && !div_done;
  wire hold_front = load_use || div_wait;   // keep PC and IF/ID

  // ================= pipeline registers =================
  reg done;
  always @(posedge clk)
    if (rst) begin
      pc <= 0; id_valid <= 0; id_ir <= 0; ex_valid <= 0; mem_valid <= 0; wb_valid <= 0;
      div_busy <= 0; done <= 0;
    end else if (!Jen) begin
      // IF -> ID
      if (!hold_front) begin
        pc <= taken ? target : pc + 9'd1;
        id_ir <= if_ir; id_pc <= pc; id_valid <= 1;
      end
      // ID -> EX (a bubble on a load-use stall; held while dividing)
      if (!div_wait) begin
        ex_valid <= id_valid && !load_use;
        ex_reg_write <= id_reg_write; ex_mem_read <= id_mem_read; ex_mem_write <= id_mem_write;
        ex_div <= id_div; ex_link <= id_link; ex_from_hi <= id_from_hi; ex_from_lo <= id_from_lo;
        ex_alu_op <= id_alu_op; ex_alu_imm <= id_alu_imm; ex_alu_shamt <= id_alu_shamt;
        ex_dst <= id_dst; ex_sh <= id_ir[10:6]; ex_pc1 <= id_pc1;
        ex_a <= rs_val; ex_b <= rt_val; ex_imm <= id_imm;
      end
      // divider busy flag
      if (ex_valid && ex_div && !div_busy) div_busy <= 1;
      else if (div_done) div_busy <= 0;
      // EX -> MEM (a bubble while dividing)
      mem_valid <= ex_valid && !div_wait;
      mem_reg_write <= ex_reg_write; mem_mem_read <= ex_mem_read; mem_mem_write <= ex_mem_write;
      mem_dst <= ex_dst; mem_addr <= ex_addr; mem_result <= ex_result; mem_store <= ex_b;
      // MEM -> WB
      wb_valid <= mem_valid; wb_reg_write <= mem_reg_write; wb_dst <= mem_dst; wb_val <= mem_val;
      // an instruction leaves WB (and writes the register file) on this edge
      done <= wb_valid;
    end

  assign InstDone = done;
endmodule
