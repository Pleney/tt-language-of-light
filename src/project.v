/*
 * Copyright (c) 2026 Language of Light authors
 * SPDX-License-Identifier: Apache-2.0
 *
 * Language of Light: turns text into flashes of light.
 *
 * Text comes from a built-in message, a live UART stream from a PC, or a
 * small loop buffer. Each byte is sent as a "light frame":
 *
 *   START(on) D0 D1 D2 D3 D4 D5 D6 D7 PARITY(even) STOP(off) STOP(off)
 *
 * one symbol per bit, LSB first. In wide mode the whole byte is shown at
 * once on the 8 uio pins for one symbol, followed by one dark symbol.
 */

`default_nettype none

module tt_um_pranay_lol (
    input  wire [7:0] ui_in,    // Dedicated inputs
    output wire [7:0] uo_out,   // Dedicated outputs
    input  wire [7:0] uio_in,   // IOs: Input path
    output wire [7:0] uio_out,  // IOs: Output path
    output wire [7:0] uio_oe,   // IOs: Enable path (active high: 0=input, 1=output)
    input  wire       ena,      // always 1 when the design is powered, so you can ignore it
    input  wire       clk,      // clock (10 MHz)
    input  wire       rst_n     // reset_n - low to reset
);

  // ------------------------------------------------------------------
  // Controls
  // ------------------------------------------------------------------
  localparam MODE_DEMO = 2'd0;  // loop the built-in message
  localparam MODE_LIVE = 2'd1;  // send whatever arrives over UART
  localparam MODE_LOOP = 2'd2;  // loop up to 12 characters typed over UART
  localparam MODE_CAL  = 2'd3;  // send 'U' (01010101) forever, for calibration

  wire [1:0] mode   = ui_in[1:0];
  wire       wide   = ui_in[2];
  wire       rx_pin = ui_in[3];
  wire [2:0] speed  = ui_in[6:4];
  wire       invert = ui_in[7];

  // ------------------------------------------------------------------
  // Free-running prescaler -> symbol tick
  // speed 0 = slowest (~9.5 symbols/s, phone camera) ... 7 = ~9.8k/s
  // ------------------------------------------------------------------
  reg [21:0] prescale;
  reg        tap_d;
  reg        tap;

  always @(*) begin
    case (speed)
      3'd0: tap = prescale[19];   // 2^20 cycles = 105 ms per symbol
      3'd1: tap = prescale[18];   //  52 ms
      3'd2: tap = prescale[17];   //  26 ms
      3'd3: tap = prescale[16];   //  13 ms
      3'd4: tap = prescale[15];   // 6.6 ms
      3'd5: tap = prescale[13];   // 1.6 ms
      3'd6: tap = prescale[11];   // 410 us
      default: tap = prescale[9]; // 102 us
    endcase
  end

  wire tick = tap & ~tap_d;

  // ------------------------------------------------------------------
  // IR carrier, ~37.9 kHz (10 MHz / 264), for driving an IR LED
  // ------------------------------------------------------------------
  reg [7:0] carrier_cnt;
  reg       carrier;

  // ------------------------------------------------------------------
  // UART
  // ------------------------------------------------------------------
  wire [7:0] rx_data;
  wire       rx_valid;
  reg        echo;
  wire       tx_pin;

  lol_uart_rx #(.DIV(87)) u_rx (
      .clk(clk), .rst_n(rst_n), .rx(rx_pin), .data(rx_data), .valid(rx_valid)
  );


  // ------------------------------------------------------------------
  // Byte sources
  // ------------------------------------------------------------------
  // Built-in message (edit freely, keep MSG_LEN in sync)
  localparam MSG_LEN = 20;
  reg [4:0] rom_idx;
  reg [7:0] rom_byte;
  always @(*) begin
    case (rom_idx)
      5'd0:  rom_byte = "H";
      5'd1:  rom_byte = "E";
      5'd2:  rom_byte = "L";
      5'd3:  rom_byte = "L";
      5'd4:  rom_byte = "O";
      5'd5:  rom_byte = " ";
      5'd6:  rom_byte = "F";
      5'd7:  rom_byte = "R";
      5'd8:  rom_byte = "O";
      5'd9:  rom_byte = "M";
      5'd10: rom_byte = " ";
      5'd11: rom_byte = "S";
      5'd12: rom_byte = "I";
      5'd13: rom_byte = "L";
      5'd14: rom_byte = "I";
      5'd15: rom_byte = "C";
      5'd16: rom_byte = "O";
      5'd17: rom_byte = "N";
      5'd18: rom_byte = "!";
      default: rom_byte = " ";
    endcase
  end

  // Live mode: one pending byte. The PC waits for the echo before sending more.
  reg [7:0] pend;
  reg       pend_valid;

  // Loop mode: 12-byte buffer (no reset needed: only read below `len`)
  localparam BUF_DEPTH = 12;
  reg [7:0] msgbuf [0:BUF_DEPTH-1];
  reg [4:0] len;     // 0..12
  reg [3:0] rd;
  wire [7:0] buf_byte = msgbuf[rd];

  reg       have_byte;
  reg [7:0] next_byte;
  always @(*) begin
    case (mode)
      MODE_DEMO: begin have_byte = 1'b1;       next_byte = rom_byte; end
      MODE_LIVE: begin have_byte = pend_valid; next_byte = pend;     end
      MODE_LOOP: begin have_byte = (len != 0); next_byte = buf_byte; end
      MODE_CAL:  begin have_byte = 1'b1;       next_byte = 8'h55;    end
      default:   begin have_byte = 1'b0;       next_byte = 8'h00;    end
    endcase
  end

  // ------------------------------------------------------------------
  // Light frame engine
  // ------------------------------------------------------------------
  reg       busy;
  reg [3:0] sym;        // symbol index within the frame
  reg       frame_wide; // frame format latched at load
  reg [7:0] cur;        // byte being sent
  reg       first;      // this byte is the first of the message
  reg       symclk;     // toggles on every symbol boundary

  wire       last_sym = frame_wide ? (sym == 4'd1) : (sym == 4'd11);
  // A new frame starts on the tick after the previous one ends, so `cur` is
  // still valid while it is echoed over UART.
  wire       load     = tick && have_byte && !busy;

  // Serial light value for the current symbol
  reg light_s;
  always @(*) begin
    case (sym)
      4'd0:  light_s = 1'b1;          // start
      4'd1:  light_s = cur[0];
      4'd2:  light_s = cur[1];
      4'd3:  light_s = cur[2];
      4'd4:  light_s = cur[3];
      4'd5:  light_s = cur[4];
      4'd6:  light_s = cur[5];
      4'd7:  light_s = cur[6];
      4'd8:  light_s = cur[7];
      4'd9:  light_s = ^cur;          // even parity
      default: light_s = 1'b0;        // stop bits
    endcase
  end

  wire light     = busy & (frame_wide ? (sym == 4'd0) : light_s);
  wire wide_show = busy & frame_wide & (sym == 4'd0);

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      prescale    <= 0;
      tap_d       <= 0;
      carrier_cnt <= 0;
      carrier     <= 0;
      busy        <= 0;
      sym         <= 0;
      frame_wide  <= 0;
      cur         <= 0;
      first       <= 0;
      symclk      <= 0;
      echo        <= 0;
      rom_idx     <= 0;
      pend        <= 0;
      pend_valid  <= 0;
      len         <= 0;
      rd          <= 0;
    end else begin
      prescale <= prescale + 1'b1;
      tap_d    <= tap;
      echo     <= 0;

      // ~37.9 kHz square wave
      if (carrier_cnt == 8'd0) begin
        carrier_cnt <= 8'd131;
        carrier     <= ~carrier;
      end else begin
        carrier_cnt <= carrier_cnt - 1'b1;
      end

      // UART receive
      if (rx_valid) begin
        if (mode == MODE_LOOP) begin
          if (rx_data == 8'h0A) begin   // newline starts a new message
            len <= 0;
            rd  <= 0;
          end else if (rx_data != 8'h0D && len != BUF_DEPTH) begin
            len <= len + 1'b1;
          end
        end else begin
          pend       <= rx_data;
          pend_valid <= 1'b1;
        end
      end

      // Frame sequencing
      if (tick) begin
        if (busy) begin
          symclk <= ~symclk;
          if (last_sym) begin
            busy <= 1'b0;
            echo <= 1'b1;               // report the finished byte over UART
          end else begin
            sym <= sym + 1'b1;
          end
        end
        if (load) begin
          busy       <= 1'b1;
          sym        <= 0;
          frame_wide <= wide;
          cur        <= next_byte;
          case (mode)
            MODE_DEMO: begin
              first   <= (rom_idx == 0);
              rom_idx <= (rom_idx == MSG_LEN - 1) ? 5'd0 : rom_idx + 1'b1;
            end
            MODE_LIVE: begin
              first      <= 1'b0;
              pend_valid <= 1'b0;
            end
            MODE_LOOP: begin
              first <= (rd == 0);
              rd    <= ({1'b0, rd} + 5'd1 >= len) ? 4'd0 : rd + 1'b1;
            end
            default: first <= 1'b0;
          endcase
        end
      end

      if (mode != MODE_LOOP && rd != 0) rd <= 0;
    end
  end

  // Loop buffer writes (separate block, no reset)
  always @(posedge clk) begin
    if (rx_valid && mode == MODE_LOOP && rx_data != 8'h0A && rx_data != 8'h0D
        && len != BUF_DEPTH)
      msgbuf[len[3:0]] <= rx_data;
  end

  // ------------------------------------------------------------------
  // Outputs
  // ------------------------------------------------------------------
  // Echo each finished byte back to the PC (also flow control for live mode)
  lol_uart_tx #(.DIV(87)) u_tx (
      .clk(clk), .rst_n(rst_n), .data(cur), .start(echo), .tx(tx_pin)
  );

  wire light_out = light ^ invert;

  assign uo_out[0] = light_out;            // main LED
  assign uo_out[1] = symclk;               // symbol clock LED (self-clocked receivers)
  assign uo_out[2] = busy;                 // frame in progress
  assign uo_out[3] = first & busy;         // marks the first character of the message
  assign uo_out[4] = tx_pin;               // UART TX (echo of each finished byte)
  assign uo_out[5] = light & carrier;      // IR: light modulated onto ~38 kHz carrier
  assign uo_out[6] = pend_valid;           // live mode: byte waiting to be sent
  assign uo_out[7] = prescale[21];         // heartbeat, ~2.4 Hz

  assign uio_out = (wide_show ? cur : 8'h00) ^ {8{invert}};  // wide mode: 8 LEDs at once
  assign uio_oe  = 8'hFF;

  // List all unused inputs to prevent warnings
  wire _unused = &{ena, uio_in, 1'b0};

endmodule
