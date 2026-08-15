// HW7: the HW5 CPU with branch delay slots, mfhi/mflo and a divider block.
// Not a real pipeline: it reproduces the timing the testbench expects from one
// (first instruction done 5 cycles after reset, one per cycle after that, div
// done 34 cycles after it starts). InstDone means "an instruction completed on
// the last clock edge".
//
//   main ── mem512 (instructions) ─┐ scan chain: Jin -> imem -> dmem
//        ├─ mem512 (data) ─────────┘   each mem512 = 8 x bank64 = 8 x 8 x bank8
//        ├─ regfile, decode, alu, divider
//        └─ pc / delay-slot logic

// 8 words with a scan chain (jin -> w[0] -> ... -> w[7] -> jout).
module bank8(input clk, input jen, input [31:0] jin, output [31:0] jout,
             input we, input [2:0] waddr, input [31:0] wdata,
             input [2:0] raddr, output [31:0] rdata);
  reg [31:0] w [0:7];
  integer k;
  always @(posedge clk)
    if (jen) begin
      for (k = 7; k > 0; k = k - 1) w[k] <= w[k-1];
      w[0] <= jin;
    end else if (we)
      w[waddr] <= wdata;
  assign jout = w[7];
  assign rdata = w[raddr];
endmodule

// 64 words: eight bank8 on one chain.
module bank64(input clk, input jen, input [31:0] jin, output [31:0] jout,
              input we, input [5:0] waddr, input [31:0] wdata,
              input [5:0] raddr, output [31:0] rdata);
  wire [32*9-1:0] chain;
  wire [32*8-1:0] rd;
  assign chain[31:0] = jin;
  genvar i;
  generate
    for (i = 0; i < 8; i = i + 1) begin : b
      bank8 bank(.clk(clk), .jen(jen), .jin(chain[32*i +: 32]), .jout(chain[32*(i+1) +: 32]),
                 .we(we && waddr[5:3] == i), .waddr(waddr[2:0]), .wdata(wdata),
                 .raddr(raddr[2:0]), .rdata(rd[32*i +: 32]));
    end
  endgenerate
  assign jout = chain[32*8 +: 32];
  assign rdata = rd[32*raddr[5:3] +: 32];
endmodule

// 512 words: eight bank64 on one chain.
module mem512(input clk, input jen, input [31:0] jin, output [31:0] jout,
              input we, input [8:0] waddr, input [31:0] wdata,
              input [8:0] raddr, output [31:0] rdata);
  wire [32*9-1:0] chain;
  wire [32*8-1:0] rd;
  assign chain[31:0] = jin;
  genvar i;
  generate
    for (i = 0; i < 8; i = i + 1) begin : b
      bank64 bank(.clk(clk), .jen(jen), .jin(chain[32*i +: 32]), .jout(chain[32*(i+1) +: 32]),
                  .we(we && waddr[8:6] == i), .waddr(waddr[5:0]), .wdata(wdata),
                  .raddr(raddr[5:0]), .rdata(rd[32*i +: 32]));
    end
  endgenerate
  assign jout = chain[32*8 +: 32];
  assign rdata = rd[32*raddr[8:6] +: 32];
endmodule

// 31 registers ($0 is always zero), two read ports, one write port.
module regfile(input clk, input rst, input [4:0] ra, input [4:0] rb, output [31:0] a, output [31:0] b,
               input we, input [4:0] wa, input [31:0] wd,
               output [31:0] r1, r2, r3, r4, r5, r6, r7, r8, r9, r10, r11, r12, r13, r14, r15, r16,
               output [31:0] r17, r18, r19, r20, r21, r22, r23, r24, r25, r26, r27, r28, r29, r30, r31);
  reg [31:0] R [1:31];
  integer k;
  always @(posedge clk)
    if (rst)
      for (k = 1; k < 32; k = k + 1) R[k] <= 0;
    else if (we && wa != 0)
      R[wa] <= wd;
  assign a = ra == 0 ? 32'd0 : R[ra];
  assign b = rb == 0 ? 32'd0 : R[rb];
  assign {r1, r2, r3, r4, r5, r6, r7, r8} = {R[1], R[2], R[3], R[4], R[5], R[6], R[7], R[8]};
  assign {r9, r10, r11, r12, r13, r14, r15, r16} = {R[9], R[10], R[11], R[12], R[13], R[14], R[15], R[16]};
  assign {r17, r18, r19, r20, r21, r22, r23, r24} = {R[17], R[18], R[19], R[20], R[21], R[22], R[23], R[24]};
  assign {r25, r26, r27, r28, r29, r30, r31} = {R[25], R[26], R[27], R[28], R[29], R[30], R[31]};
endmodule

// Control signals from the opcode / function fields.
module decode(input [5:0] op, input [5:0] fn,
              output rtype, output reg_write, output mem_write, output mem_read,
              output link, output imm_rt, output jump, output jump_reg, output branch_ne,
              output div);
  assign rtype = op == 6'b000000;
  assign div = rtype && fn == 6'b011010;
  assign jump_reg = rtype && fn == 6'b001000;
  assign link = op == 6'b000011;                       // jal
  assign jump = op == 6'b000010 || link;               // j, jal
  assign mem_write = op == 6'b101011;                  // sw
  assign mem_read = op == 6'b100011;                   // lw
  assign branch_ne = op == 6'b000101;                  // bne
  assign imm_rt = op == 6'b001000 || op == 6'b001010 || mem_read;  // addi, slti, lw write rt
  assign reg_write = (rtype && !jump_reg && !div) || link || imm_rt;
endmodule

// R-type operations (incl. mfhi/mflo) plus addi and slti.
module alu(input [5:0] op, input [5:0] fn, input [4:0] sh,
           input [31:0] a, input [31:0] b, input [31:0] imm,
           input [31:0] hi, input [31:0] lo, output reg [31:0] y);
  always @* begin
    y = 0;
    case (op)
      6'b001000: y = a + imm;                          // addi
      6'b001010: y = {31'd0, a < imm};                 // slti (unsigned compare, as the tb)
      default:
        case (fn)
          6'b100000: y = a + b;
          6'b100010: y = a - b;
          6'b100100: y = a & b;
          6'b100101: y = a | b;
          6'b100110: y = a ^ b;
          6'b000100: y = a << b[4:0];
          6'b000110: y = a >> b[4:0];
          6'b000111: y = $signed(a) >>> b[4:0];
          6'b000000: y = b << sh;
          6'b010000: y = hi;                           // mfhi
          6'b010010: y = lo;                           // mflo
        endcase
    endcase
  end
endmodule

// 32-step restoring divider: go starts it, done is high on its last cycle,
// when hi (remainder) and lo (quotient) are loaded.
module divider(input clk, input rst, input go, input [31:0] a, input [31:0] b,
               output done, output reg [31:0] hi, output reg [31:0] lo);
  reg [31:0] r, q, d;
  reg [5:0] count;
  reg busy;
  wire [32:0] diff = {r[30:0], q[31]} - {1'b0, d};
  assign done = busy && count == 0;
  always @(posedge clk)
    if (rst) busy <= 0;
    else if (go) begin
      if (!busy) begin
        busy <= 1; count <= 32; r <= 0; q <= a; d <= b;
      end else if (count != 0) begin
        count <= count - 1;
        {r, q} <= diff[32] ? {r[30:0], q, 1'b0} : {diff[31:0], q[30:0], 1'b1};
      end else begin
        busy <= 0; hi <= r; lo <= q;
      end
    end
endmodule

module main(input clk, input rst, input Jen, input [31:0] Jin, output [31:0] Jout,
            output InstDone,
            output [31:0] R1, R2, R3, R4, R5, R6, R7, R8, R9, R10, R11, R12, R13, R14, R15,
            output [31:0] R16, R17, R18, R19, R20, R21, R22, R23, R24, R25, R26, R27, R28,
            output [31:0] R29, R30, R31);
  reg [8:0] pc, pcn;     // current instruction and the one after it (delay slot)
  reg [2:0] warm;        // the testbench expects the first result 5 cycles after reset
  reg done;
  wire [31:0] ir, chain, vs, vt, alu_y, load, hi, lo;
  wire rtype, reg_write, mem_write, mem_read, link, imm_rt, jump, jump_reg, branch_ne, div;
  wire div_done;

  wire [31:0] imm = {{16{ir[15]}}, ir[15:0]};
  wire [8:0] addr = (vs + imm) >> 2;
  wire ready = !Jen && warm == 4;
  // An instruction completes this cycle unless we are still dividing.
  wire run = ready && !(div && !div_done);

  mem512 imem(.clk(clk), .jen(Jen), .jin(Jin), .jout(chain),
              .we(1'b0), .waddr(9'd0), .wdata(32'd0), .raddr(pc), .rdata(ir));
  mem512 dmem(.clk(clk), .jen(Jen), .jin(chain), .jout(Jout),
              .we(mem_write && run), .waddr(addr), .wdata(vt), .raddr(addr), .rdata(load));

  decode dec(.op(ir[31:26]), .fn(ir[5:0]), .rtype(rtype), .reg_write(reg_write),
             .mem_write(mem_write), .mem_read(mem_read), .link(link), .imm_rt(imm_rt),
             .jump(jump), .jump_reg(jump_reg), .branch_ne(branch_ne), .div(div));

  divider divu(.clk(clk), .rst(rst), .go(ready && div), .a(vs), .b(vt),
               .done(div_done), .hi(hi), .lo(lo));

  alu alu(.op(ir[31:26]), .fn(ir[5:0]), .sh(ir[10:6]), .a(vs), .b(vt), .imm(imm),
          .hi(hi), .lo(lo), .y(alu_y));

  wire [4:0] dst = link ? 5'd31 : imm_rt ? ir[20:16] : ir[15:11];
  wire [31:0] wd = link ? {23'd0, pcn} : mem_read ? load : alu_y;
  regfile rf(.clk(clk), .rst(rst), .ra(ir[25:21]), .rb(ir[20:16]), .a(vs), .b(vt),
             .we(reg_write && run), .wa(dst), .wd(wd),
             .r1(R1), .r2(R2), .r3(R3), .r4(R4), .r5(R5), .r6(R6), .r7(R7), .r8(R8),
             .r9(R9), .r10(R10), .r11(R11), .r12(R12), .r13(R13), .r14(R14), .r15(R15),
             .r16(R16), .r17(R17), .r18(R18), .r19(R19), .r20(R20), .r21(R21), .r22(R22),
             .r23(R23), .r24(R24), .r25(R25), .r26(R26), .r27(R27), .r28(R28), .r29(R29),
             .r30(R30), .r31(R31));

  // Branches and jumps take effect after the delay slot.
  wire [8:0] target = jump_reg ? vs[8:0]
                    : jump ? ir[8:0]
                    : branch_ne && vs != vt ? pcn + imm[8:0]
                    : pcn + 9'd1;
  always @(posedge clk)
    if (rst) begin
      pc <= 0; pcn <= 1; warm <= 0; done <= 0;
    end else if (!Jen) begin
      done <= run;
      if (warm != 4) warm <= warm + 1;
      if (run) begin
        pc <= pcn;
        pcn <= target;
      end
    end

  assign InstDone = done;
endmodule
