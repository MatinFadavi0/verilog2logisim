// HW7: 5-stage pipelined MIPS, drawn as
//   pc_unit -> imem -> if_id -> decode (+regfile) -> id_ex -> execute -> ex_mem -> mem_stage -> mem_wb
// - Branches/jumps are resolved in decode and take effect after one delay slot.
// - decode forwards operands from EX, MEM and WB; hazard stalls a load-use for
//   one cycle and holds the front of the pipeline while div runs in execute.
// - InstDone: an instruction finished write-back on the last edge.
// Reused blocks: memory (HW4), regfile, alu, divider, control (HW5).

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

// ================= IF =================
module pc_unit(input clk, input rst, input run, input hold,
               input taken, input [8:0] target, output reg [8:0] pc);
  always @(posedge clk)
    if (rst) pc <= 0;
    else if (run && !hold) pc <= taken ? target : pc + 9'd1;
endmodule

module if_id(input clk, input rst, input run, input hold,
             input [31:0] ir_in, input [8:0] pc_in,
             output reg valid, output reg [31:0] ir, output reg [8:0] pc);
  always @(posedge clk)
    if (rst) begin valid <= 0; ir <= 0; end
    else if (run && !hold) begin valid <= 1; ir <= ir_in; pc <= pc_in; end
endmodule

// ================= ID =================
// Decode, operand forwarding and the branch/jump decision.
module decode(input valid, input [31:0] ir, input [8:0] pc,
              input [31:0] rf_a, input [31:0] rf_b,
              input ex_w, input [4:0] ex_dst, input [31:0] ex_val,
              input mem_w, input [4:0] mem_dst, input [31:0] mem_val,
              input wb_w, input [4:0] wb_dst, input [31:0] wb_val,
              output [3:0] alu_op, output alu_imm, output alu_shamt,
              output reg_write, output mem_read, output mem_write,
              output link, output div, output from_hi, output from_lo,
              output [4:0] dst, output [4:0] sh, output [8:0] pc1,
              output [31:0] a, output [31:0] b, output [31:0] imm,
              output [4:0] rs, output [4:0] rt, output taken, output [8:0] target);
  wire dst_rt, jump, jump_reg, branch_ne;
  control ctl(.op(ir[31:26]), .fn(ir[5:0]), .alu_op(alu_op), .alu_imm(alu_imm),
              .alu_shamt(alu_shamt), .reg_write(reg_write), .dst_rt(dst_rt), .link(link),
              .mem_read(mem_read), .mem_write(mem_write), .jump(jump), .jump_reg(jump_reg),
              .branch_ne(branch_ne), .div(div), .from_hi(from_hi), .from_lo(from_lo));
  assign rs = ir[25:21];
  assign rt = ir[20:16];
  forward fa(.r(rs), .from_rf(rf_a), .ex_w(ex_w), .ex_dst(ex_dst), .ex_val(ex_val),
             .mem_w(mem_w), .mem_dst(mem_dst), .mem_val(mem_val),
             .wb_w(wb_w), .wb_dst(wb_dst), .wb_val(wb_val), .v(a));
  forward fb(.r(rt), .from_rf(rf_b), .ex_w(ex_w), .ex_dst(ex_dst), .ex_val(ex_val),
             .mem_w(mem_w), .mem_dst(mem_dst), .mem_val(mem_val),
             .wb_w(wb_w), .wb_dst(wb_dst), .wb_val(wb_val), .v(b));
  assign imm = {{16{ir[15]}}, ir[15:0]};
  assign dst = link ? 5'd31 : dst_rt ? rt : ir[15:11];
  assign sh = ir[10:6];
  assign pc1 = pc + 9'd1;
  assign taken = valid && (jump || jump_reg || (branch_ne && a != b));
  assign target = jump_reg ? a[8:0] : jump ? ir[8:0] : pc1 + imm[8:0];
endmodule

// Stall a load-use for one cycle; hold the front while div runs.
module hazard(input id_valid, input [4:0] rs, input [4:0] rt,
              input ex_valid, input ex_mem_read, input [4:0] ex_dst, input div_wait,
              output load_use, output hold_front);
  assign load_use = id_valid && ex_valid && ex_mem_read && ex_dst != 0
                    && (ex_dst == rs || ex_dst == rt);
  assign hold_front = load_use || div_wait;
endmodule

module id_ex(input clk, input rst, input run, input hold, input bubble,
             input valid_in, input [3:0] alu_op_in, input alu_imm_in, input alu_shamt_in,
             input reg_write_in, input mem_read_in, input mem_write_in,
             input link_in, input div_in, input from_hi_in, input from_lo_in,
             input [4:0] dst_in, input [4:0] sh_in, input [8:0] pc1_in,
             input [31:0] a_in, input [31:0] b_in, input [31:0] imm_in,
             output reg valid, output reg [3:0] alu_op, output reg alu_imm, output reg alu_shamt,
             output reg reg_write, output reg mem_read, output reg mem_write,
             output reg link, output reg div, output reg from_hi, output reg from_lo,
             output reg [4:0] dst, output reg [4:0] sh, output reg [8:0] pc1,
             output reg [31:0] a, output reg [31:0] b, output reg [31:0] imm);
  always @(posedge clk)
    if (rst) valid <= 0;
    else if (run && !hold) begin
      valid <= valid_in && !bubble;
      alu_op <= alu_op_in; alu_imm <= alu_imm_in; alu_shamt <= alu_shamt_in;
      reg_write <= reg_write_in; mem_read <= mem_read_in; mem_write <= mem_write_in;
      link <= link_in; div <= div_in; from_hi <= from_hi_in; from_lo <= from_lo_in;
      dst <= dst_in; sh <= sh_in; pc1 <= pc1_in; a <= a_in; b <= b_in; imm <= imm_in;
    end
endmodule

// ================= EX =================
module execute(input clk, input rst, input run, input valid,
               input [3:0] alu_op, input alu_imm, input alu_shamt,
               input reg_write, input mem_read, input link, input div,
               input from_hi, input from_lo, input [4:0] sh, input [8:0] pc1,
               input [31:0] a, input [31:0] b, input [31:0] imm,
               output [31:0] result, output [8:0] addr, output fwd_w, output div_wait);
  wire [31:0] alu_y, hi, lo;
  wire div_done;
  reg busy;
  alu alu(.op(alu_op), .a(alu_shamt ? b : a),
          .b(alu_shamt ? {27'd0, sh} : alu_imm ? imm : b), .y(alu_y));
  divider divu(.clk(clk), .start(valid && div && !busy && run), .dividend(a), .divisor(b),
               .done(div_done), .quotient(lo), .remainder(hi));
  always @(posedge clk)
    if (rst) busy <= 0;
    else if (run && valid && div && !busy) busy <= 1;
    else if (div_done) busy <= 0;
  assign div_wait = valid && div && !div_done;
  assign result = link ? {23'd0, pc1} : from_hi ? hi : from_lo ? lo : alu_y;
  assign addr = (a + imm) >> 2;
  // A load's value only exists in MEM, so EX forwards everything else.
  assign fwd_w = valid && reg_write && !mem_read;
endmodule

module ex_mem(input clk, input rst, input run, input bubble,
              input valid_in, input reg_write_in, input mem_read_in, input mem_write_in,
              input [4:0] dst_in, input [8:0] addr_in, input [31:0] result_in, input [31:0] store_in,
              output reg valid, output reg reg_write, output reg mem_read, output reg mem_write,
              output reg [4:0] dst, output reg [8:0] addr, output reg [31:0] result,
              output reg [31:0] store, output fwd_w);
  assign fwd_w = valid && reg_write;
  always @(posedge clk)
    if (rst) valid <= 0;
    else if (run) begin
      valid <= valid_in && !bubble;
      reg_write <= reg_write_in; mem_read <= mem_read_in; mem_write <= mem_write_in;
      dst <= dst_in; addr <= addr_in; result <= result_in; store <= store_in;
    end
endmodule

// ================= MEM =================
module mem_stage(input clk, input jen, input [31:0] jin, output [31:0] jout,
                 input valid, input mem_read, input mem_write,
                 input [8:0] addr, input [31:0] store, input [31:0] result,
                 output [31:0] val);
  wire [31:0] load;
  memory dmem(.clk(clk), .jen(jen), .jin(jin), .jout(jout),
              .we(valid && mem_write && !jen), .addr(addr), .din(store), .dout(load));
  assign val = mem_read ? load : result;
endmodule

// ================= WB =================
module mem_wb(input clk, input rst, input run,
              input valid_in, input reg_write_in, input [4:0] dst_in, input [31:0] val_in,
              output reg valid, output reg reg_write, output reg [4:0] dst, output reg [31:0] val,
              output reg done, output write);
  assign write = valid && reg_write && run;   // write the register file / forward
  always @(posedge clk)
    if (rst) begin valid <= 0; done <= 0; end
    else if (run) begin
      valid <= valid_in; reg_write <= reg_write_in; dst <= dst_in; val <= val_in;
      done <= valid;   // the instruction in WB writes the register file on this edge
    end
endmodule

module main(input clk, input rst, input Jen, input [31:0] Jin, output [31:0] Jout,
            output InstDone,
            output [31:0] R1, R2, R3, R4, R5, R6, R7, R8, R9, R10, R11, R12, R13, R14, R15,
            output [31:0] R16, R17, R18, R19, R20, R21, R22, R23, R24, R25, R26, R27, R28,
            output [31:0] R29, R30, R31);
  wire run = !Jen;
  wire hold_front, load_use, div_wait;

  // ---- IF ----
  wire [8:0] pc, target;
  wire taken;
  wire [31:0] ir_f, chain;
  pc_unit pcu(.clk(clk), .rst(rst), .run(run), .hold(hold_front),
              .taken(taken), .target(target), .pc(pc));
  memory imem(.clk(clk), .jen(Jen), .jin(Jin), .jout(chain),
              .we(1'b0), .addr(pc), .din(32'd0), .dout(ir_f));
  wire id_valid;
  wire [31:0] id_ir;
  wire [8:0] id_pc;
  if_id ifid(.clk(clk), .rst(rst), .run(run), .hold(hold_front), .ir_in(ir_f), .pc_in(pc),
             .valid(id_valid), .ir(id_ir), .pc(id_pc));

  // ---- ID: the register file reads the instruction's rs/rt; decode does the rest ----
  wire [4:0] id_rs, id_rt, id_dst, id_sh;
  wire [31:0] rf_a, rf_b, id_a, id_b, id_imm;
  wire [8:0] id_pc1;
  wire [3:0] id_alu_op;
  wire id_alu_imm, id_alu_shamt, id_reg_write, id_mem_read, id_mem_write;
  wire id_link, id_div, id_from_hi, id_from_lo;
  wire ex_fwd, mem_fwd, wb_write, mem_valid, mem_reg_write, wb_valid, wb_reg_write;
  wire [4:0] ex_dst, mem_dst, wb_dst;
  wire [31:0] ex_result, mem_val, wb_val;
  regfile rf(.clk(clk), .rst(rst), .ra(id_ir[25:21]), .rb(id_ir[20:16]), .a(rf_a), .b(rf_b),
             .we(wb_write), .wa(wb_dst), .wd(wb_val),
             .r1(R1), .r2(R2), .r3(R3), .r4(R4), .r5(R5), .r6(R6), .r7(R7), .r8(R8),
             .r9(R9), .r10(R10), .r11(R11), .r12(R12), .r13(R13), .r14(R14), .r15(R15),
             .r16(R16), .r17(R17), .r18(R18), .r19(R19), .r20(R20), .r21(R21), .r22(R22),
             .r23(R23), .r24(R24), .r25(R25), .r26(R26), .r27(R27), .r28(R28), .r29(R29),
             .r30(R30), .r31(R31));
  decode dec(.valid(id_valid), .ir(id_ir), .pc(id_pc), .rf_a(rf_a), .rf_b(rf_b),
             .ex_w(ex_fwd), .ex_dst(ex_dst), .ex_val(ex_result),
             .mem_w(mem_fwd), .mem_dst(mem_dst), .mem_val(mem_val),
             .wb_w(wb_write), .wb_dst(wb_dst), .wb_val(wb_val),
             .rs(id_rs), .rt(id_rt), .a(id_a), .b(id_b), .imm(id_imm), .dst(id_dst),
             .sh(id_sh), .pc1(id_pc1), .alu_op(id_alu_op), .alu_imm(id_alu_imm),
             .alu_shamt(id_alu_shamt), .reg_write(id_reg_write), .mem_read(id_mem_read),
             .mem_write(id_mem_write), .link(id_link), .div(id_div), .from_hi(id_from_hi),
             .from_lo(id_from_lo), .taken(taken), .target(target));
  wire ex_valid, ex_mem_read;
  hazard hz(.id_valid(id_valid), .rs(id_rs), .rt(id_rt), .ex_valid(ex_valid),
            .ex_mem_read(ex_mem_read), .ex_dst(ex_dst), .div_wait(div_wait),
            .load_use(load_use), .hold_front(hold_front));

  // ---- ID/EX ----
  wire [3:0] ex_alu_op;
  wire ex_alu_imm, ex_alu_shamt, ex_reg_write, ex_mem_write, ex_link, ex_div, ex_from_hi, ex_from_lo;
  wire [4:0] ex_sh;
  wire [8:0] ex_pc1;
  wire [31:0] ex_a, ex_b, ex_imm;
  id_ex idex(.clk(clk), .rst(rst), .run(run), .hold(div_wait), .bubble(load_use),
             .valid_in(id_valid), .alu_op_in(id_alu_op), .alu_imm_in(id_alu_imm),
             .alu_shamt_in(id_alu_shamt), .reg_write_in(id_reg_write), .mem_read_in(id_mem_read),
             .mem_write_in(id_mem_write), .link_in(id_link), .div_in(id_div),
             .from_hi_in(id_from_hi), .from_lo_in(id_from_lo), .dst_in(id_dst), .sh_in(id_sh),
             .pc1_in(id_pc1), .a_in(id_a), .b_in(id_b), .imm_in(id_imm),
             .valid(ex_valid), .alu_op(ex_alu_op), .alu_imm(ex_alu_imm), .alu_shamt(ex_alu_shamt),
             .reg_write(ex_reg_write), .mem_read(ex_mem_read), .mem_write(ex_mem_write),
             .link(ex_link), .div(ex_div), .from_hi(ex_from_hi), .from_lo(ex_from_lo),
             .dst(ex_dst), .sh(ex_sh), .pc1(ex_pc1), .a(ex_a), .b(ex_b), .imm(ex_imm));

  // ---- EX ----
  wire [8:0] ex_addr;
  execute exu(.clk(clk), .rst(rst), .run(run), .valid(ex_valid), .alu_op(ex_alu_op),
              .alu_imm(ex_alu_imm), .alu_shamt(ex_alu_shamt), .reg_write(ex_reg_write),
              .mem_read(ex_mem_read), .link(ex_link), .div(ex_div), .from_hi(ex_from_hi),
              .from_lo(ex_from_lo), .sh(ex_sh), .pc1(ex_pc1), .a(ex_a), .b(ex_b), .imm(ex_imm),
              .result(ex_result), .addr(ex_addr), .fwd_w(ex_fwd), .div_wait(div_wait));

  // ---- EX/MEM ----
  wire mem_mem_read, mem_mem_write;
  wire [8:0] mem_addr;
  wire [31:0] mem_result, mem_store;
  ex_mem exmem(.clk(clk), .rst(rst), .run(run), .bubble(div_wait),
               .valid_in(ex_valid), .reg_write_in(ex_reg_write), .mem_read_in(ex_mem_read),
               .mem_write_in(ex_mem_write), .dst_in(ex_dst), .addr_in(ex_addr),
               .result_in(ex_result), .store_in(ex_b),
               .valid(mem_valid), .reg_write(mem_reg_write), .mem_read(mem_mem_read),
               .mem_write(mem_mem_write), .dst(mem_dst), .addr(mem_addr),
               .result(mem_result), .store(mem_store), .fwd_w(mem_fwd));

  // ---- MEM ----
  mem_stage mem(.clk(clk), .jen(Jen), .jin(chain), .jout(Jout), .valid(mem_valid),
                .mem_read(mem_mem_read), .mem_write(mem_mem_write), .addr(mem_addr),
                .store(mem_store), .result(mem_result), .val(mem_val));

  // ---- MEM/WB ----
  mem_wb memwb(.clk(clk), .rst(rst), .run(run), .valid_in(mem_valid),
               .reg_write_in(mem_reg_write), .dst_in(mem_dst), .val_in(mem_val),
               .valid(wb_valid), .reg_write(wb_reg_write), .dst(wb_dst), .val(wb_val),
               .done(InstDone), .write(wb_write));
endmodule
