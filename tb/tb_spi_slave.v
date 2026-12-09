`timescale 1ns/1ps

// 四档（CPOL/CPHA）同拍回归：每档独立复位后跑同一组读写/保护/装帧试炼。
// ROW 行格式保持不变，供后端节拍解析；mode 字段给出当前时序档。
module tb_spi_slave;
    reg clk = 0;
    reg rst_n = 0;
    reg [1:0] mode_sel = 0;
    reg cs_n = 1;
    reg sclk = 0;
    reg mosi = 0;
    wire miso;
    wire busy;
    wire [7:0] reg_id, reg_status, reg_ctrl, reg_data, reg_count, reg_flags, reg_shadow, reg_ver;

    always #5 clk = ~clk; // 100MHz 系统钟

    spi_slave_top dut (
        .clk(clk), .rst_n(rst_n), .mode_sel(mode_sel),
        .cs_n(cs_n), .sclk(sclk), .mosi(mosi), .miso(miso), .busy(busy),
        .reg_id(reg_id), .reg_status(reg_status), .reg_ctrl(reg_ctrl), .reg_data(reg_data),
        .reg_count(reg_count), .reg_flags(reg_flags), .reg_shadow(reg_shadow), .reg_ver(reg_ver)
    );

    integer cycle;
    integer fail;
    integer i;
    integer m;
    reg [7:0] rx;

    task sys_tick;
        begin
            @(posedge clk);
            #1;
            cycle = cycle + 1;
            $display("ROW %0d mode=%0d cs=%0d sclk=%0d mosi=%0d miso=%0d busy=%0d id=%02h st=%02h ct=%02h da=%02h cn=%02h fl=%02h sh=%02h ve=%02h",
                cycle, mode_sel, cs_n, sclk, mosi, miso, busy,
                reg_id, reg_status, reg_ctrl, reg_data, reg_count, reg_flags, reg_shadow, reg_ver);
        end
    endtask

    // 通用字节传输：按当前 mode_sel 的 CPOL/CPHA 决定采样/更新边，MSB-first
    task spi_xfer;
        input [7:0] din;
        output [7:0] dout;
        integer b;
        reg cpol;
        reg cpha;
        begin
            cpol = mode_sel[1];
            cpha = mode_sel[0];
            dout = 8'h00;
            sclk = cpol; // 空闲电平
            repeat (2) sys_tick;
            for (b = 7; b >= 0; b = b - 1) begin
                if (cpha == 1'b0) begin
                    // CPHA=0：先放数据，再到采样沿，再回更新沿
                    mosi = din[b];
                    repeat (2) sys_tick;
                    sclk = ~cpol; // 采样沿
                    repeat (2) sys_tick;
                    dout = {dout[6:0], miso};
                    sclk = cpol;  // 更新沿
                    repeat (2) sys_tick;
                end else begin
                    // CPHA=1：先到采样沿，再放数据，回更新沿
                    sclk = ~cpol; // 采样沿
                    repeat (2) sys_tick;
                    mosi = din[b];
                    repeat (2) sys_tick;
                    dout = {dout[6:0], miso};
                    sclk = cpol;  // 更新沿
                    repeat (2) sys_tick;
                end
            end
            mosi = 0;
        end
    endtask

    task spi_write8;
        input [6:0] a;
        input [7:0] v;
        reg [7:0] dummy;
        begin
            cs_n = 0;
            repeat (3) sys_tick;
            spi_xfer({1'b1, a}, dummy);
            spi_xfer(v, dummy);
            cs_n = 1;
            sclk = mode_sel[1];
            mosi = 0;
            repeat (4) sys_tick;
        end
    endtask

    task spi_read8;
        input [6:0] a;
        output [7:0] v;
        reg [7:0] dummy;
        begin
            cs_n = 0;
            repeat (3) sys_tick;
            spi_xfer({1'b0, a}, dummy);
            spi_xfer(8'h00, v);
            cs_n = 1;
            sclk = mode_sel[1];
            mosi = 0;
            repeat (4) sys_tick;
        end
    endtask

    // 单个时序档的完整试炼序列，返回该档失败条数
    task run_mode;
        input [1:0] mm;
        output integer mode_fail;
        begin
            mode_fail = 0;
            mode_sel = mm;
            repeat (2) sys_tick;
            rst_n = 0;
            repeat (4) sys_tick;
            rst_n = 1;
            repeat (3) sys_tick;

            // 读身份
            spi_read8(7'h00, rx);
            if (rx !== 8'hA5) begin $display("FAIL mode=%0d id got=%02h", mm, rx); mode_fail = mode_fail + 1; end
            if (reg_id !== 8'hA5) begin $display("FAIL mode=%0d reg_id", mm); mode_fail = mode_fail + 1; end

            // 写数据并读回：墙面=整字节，读回与墙面一致（位序不得对调）
            spi_write8(7'h03, 8'h5C);
            if (reg_data !== 8'h5C) begin $display("FAIL mode=%0d data write got=%02h", mm, reg_data); mode_fail = mode_fail + 1; end
            if (reg_shadow !== 8'h5C) begin $display("FAIL mode=%0d shadow", mm); mode_fail = mode_fail + 1; end
            spi_read8(7'h03, rx);
            if (rx !== 8'h5C) begin $display("FAIL mode=%0d data read got=%02h", mm, rx); mode_fail = mode_fail + 1; end

            // 非对称字节再验一次，专门暴露左右对调
            spi_write8(7'h03, 8'hA6);
            spi_read8(7'h03, rx);
            if (reg_data !== 8'hA6 || rx !== 8'hA6) begin
                $display("FAIL mode=%0d twist-check da=%02h rd=%02h want=a6", mm, reg_data, rx); mode_fail = mode_fail + 1;
            end

            // 写控制
            spi_write8(7'h02, 8'h11);
            if (reg_ctrl !== 8'h11) begin $display("FAIL mode=%0d ctrl", mm); mode_fail = mode_fail + 1; end

            // 禁写身份
            spi_write8(7'h00, 8'hFF);
            if (reg_id !== 8'hA5) begin $display("FAIL mode=%0d id overwritten", mm); mode_fail = mode_fail + 1; end
            if ((reg_flags & 8'h02) == 0) begin $display("FAIL mode=%0d flags no id-protect", mm); mode_fail = mode_fail + 1; end

            // 版本只读：写入不得改值并记禁写标志
            spi_write8(7'h07, 8'hEE);
            if (reg_ver !== 8'h31) begin $display("FAIL mode=%0d ver overwritten=%02h", mm, reg_ver); mode_fail = mode_fail + 1; end
            if ((reg_flags & 8'h02) == 0) begin $display("FAIL mode=%0d flags no ver-protect", mm); mode_fail = mode_fail + 1; end
            spi_read8(7'h07, rx);
            if (rx !== 8'h31) begin $display("FAIL mode=%0d ver read %02h", mm, rx); mode_fail = mode_fail + 1; end

            // 计数应前进（每完成一个数据相位 +1，写读共 6+ 笔）
            if (reg_count < 8'h05) begin $display("FAIL mode=%0d count=%02h", mm, reg_count); mode_fail = mode_fail + 1; end

            // 片选中途抬起：记半截标志
            cs_n = 0;
            repeat (2) sys_tick;
            mosi = 1; sclk = ~mode_sel[1]; repeat (2) sys_tick; sclk = mode_sel[1]; repeat (2) sys_tick;
            cs_n = 1;
            repeat (4) sys_tick;
            if ((reg_flags & 8'h01) == 0) begin $display("FAIL mode=%0d mid abort flag", mm); mode_fail = mode_fail + 1; end

            // 复位清零可写寄存器，身份/版本保留
            rst_n = 0;
            repeat (3) sys_tick;
            rst_n = 1;
            repeat (3) sys_tick;
            if (reg_data !== 8'h00 || reg_ctrl !== 8'h00 || reg_count !== 8'h00) begin
                $display("FAIL mode=%0d reset clear", mm); mode_fail = mode_fail + 1;
            end
            if (reg_id !== 8'hA5 || reg_ver !== 8'h31) begin
                $display("FAIL mode=%0d reset keep id/ver", mm); mode_fail = mode_fail + 1;
            end

            // 复位后再写一笔确认可用
            spi_write8(7'h03, 8'hA0);
            if (reg_data !== 8'hA0) begin $display("FAIL mode=%0d post-reset write", mm); mode_fail = mode_fail + 1; end

            // 连续两笔写
            spi_write8(7'h02, 8'h22);
            spi_write8(7'h03, 8'h33);
            if (reg_ctrl !== 8'h22 || reg_data !== 8'h33) begin
                $display("FAIL mode=%0d multi write", mm); mode_fail = mode_fail + 1;
            end

            // 忙灯收口：片选释放后忙灯须灭
            if (busy !== 1'b0) begin $display("FAIL mode=%0d busy stuck", mm); mode_fail = mode_fail + 1; end

            $display("MODE_DONE mode=%0d fail=%0d", mm, mode_fail);
        end
    endtask

    integer per_fail;
    initial begin
        cycle = 0;
        fail = 0;
        $display("BEGIN spislave tb");
        cs_n = 1;
        sclk = 0;
        mosi = 0;
        mode_sel = 0;
        rst_n = 0;
        repeat (5) sys_tick;
        rst_n = 1;
        repeat (3) sys_tick;

        for (m = 0; m < 4; m = m + 1) begin
            run_mode(m[1:0], per_fail);
            fail = fail + per_fail;
        end

        if (fail == 0)
            $display("PASS all");
        else
            $display("FAIL count=%0d", fail);
        $finish;
    end
endmodule
