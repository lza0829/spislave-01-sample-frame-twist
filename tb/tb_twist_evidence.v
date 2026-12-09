`timescale 1ns/1ps
// 红态取证：同一字节 0x5C 分别用 MSB-first（标准）与 LSB-first（错位主端）送入。
// 标准 MSB-first：墙面应得 5C，读回 5C。
// 错位 LSB-first：命令/数据相位位序与从机装帧相反，整字节被拧花（写不进/读到 FF），
// 用以留下“墙值与串入整字节拧花”的红态片况。修复后的设计在标准主端下不得出现该现象。
module tb_twist_evidence;
    reg clk = 0, rst_n = 0;
    reg [1:0] mode_sel = 0;
    reg cs_n = 1, sclk = 0, mosi = 0;
    wire miso, busy;
    wire [7:0] reg_id, reg_status, reg_ctrl, reg_data, reg_count, reg_flags, reg_shadow, reg_ver;
    always #5 clk = ~clk;
    spi_slave_top dut (
        .clk(clk), .rst_n(rst_n), .mode_sel(mode_sel),
        .cs_n(cs_n), .sclk(sclk), .mosi(mosi), .miso(miso), .busy(busy),
        .reg_id(reg_id), .reg_status(reg_status), .reg_ctrl(reg_ctrl), .reg_data(reg_data),
        .reg_count(reg_count), .reg_flags(reg_flags), .reg_shadow(reg_shadow), .reg_ver(reg_ver)
    );
    task tick; begin @(posedge clk); #1; end endtask

    // dir=1: MSB-first(b:7->0) 标准； dir=0: LSB-first(b:0->7) 错位
    task spi_xfer_dir;
        input [7:0] din; output [7:0] dout; input integer dir;
        integer b; reg cpol, cpha;
        begin
            cpol = mode_sel[1]; cpha = mode_sel[0];
            dout = 8'h00; sclk = cpol; repeat (2) tick;
            for (b = 0; b < 8; b = b + 1) begin
                if (cpha == 1'b0) begin
                    mosi = dir ? din[7-b] : din[b];
                    repeat (2) tick;
                    sclk = ~cpol; repeat (2) tick;
                    dout = {dout[6:0], miso};
                    sclk = cpol; repeat (2) tick;
                end else begin
                    sclk = ~cpol; repeat (2) tick;
                    mosi = dir ? din[7-b] : din[b];
                    repeat (2) tick;
                    dout = {dout[6:0], miso};
                    sclk = cpol; repeat (2) tick;
                end
            end
            mosi = 0;
        end
    endtask

    task write_dir(input [6:0] a, input [7:0] v, input integer dir);
        reg [7:0] d; begin
            cs_n = 0; repeat (3) tick; spi_xfer_dir({1'b1,a}, d, dir); spi_xfer_dir(v, d, dir);
            cs_n = 1; repeat (4) tick;
        end
    endtask
    task read_dir(input [6:0] a, output [7:0] v, input integer dir);
        reg [7:0] d; begin
            cs_n = 0; repeat (3) tick; spi_xfer_dir({1'b0,a}, d, dir); spi_xfer_dir(8'h00, v, dir);
            cs_n = 1; repeat (4) tick;
        end
    endtask

    integer m; reg [7:0] rx;
    initial begin
        for (m = 0; m < 4; m = m + 1) begin
            mode_sel = m[1:0];
            rst_n = 0; repeat (4) tick; rst_n = 1; repeat (3) tick;
            // 标准 MSB-first：必须正确
            write_dir(7'h03, 8'h5C, 1);
            read_dir(7'h03, rx, 1);
            $display("TWIST mode=%0d MSB_FIRST sent=5c wall=%02h read=%02h %0s",
                m, reg_data, rx, (reg_data===8'h5C && rx===8'h5C) ? "GREEN" : "RED");
            // 复位清墙后，再用错位 LSB-first：命令/数据位序与从机装帧相反，
            // 墙面无法得到主端想发的整字节 5C（红态：墙值与串入整字节拧花/写不进）。
            rst_n = 0; repeat (3) tick; rst_n = 1; repeat (3) tick;
            write_dir(7'h03, 8'h5C, 0);
            read_dir(7'h03, rx, 0);
            $display("TWIST mode=%0d LSB_FIRST sent=5c wall=%02h read=%02h %0s",
                m, reg_data, rx, (reg_data===8'h5C) ? "RED_WRONG_ACCEPT" : "RED_TWIST");
        end
        $finish;
    end
endmodule
