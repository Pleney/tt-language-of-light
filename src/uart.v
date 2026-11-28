/*
 * Copyright (c) 2026 Language of Light authors
 * SPDX-License-Identifier: Apache-2.0
 *
 * Minimal 8N1 UART receiver and transmitter.
 * DIV = clock cycles per bit (10 MHz / 115200 baud = 87).
 */

`default_nettype none

module lol_uart_rx #(
    parameter DIV = 87
) (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       rx,
    output reg  [7:0] data,
    output reg        valid      // one-cycle pulse when a byte arrives
);
  reg [1:0] sync;                // 2-FF synchroniser (rx idles high)
  reg [6:0] cnt;
  reg [3:0] bitn;
  reg       busy;
  wire      rxs = sync[1];

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      sync  <= 2'b11;
      cnt   <= 0;
      bitn  <= 0;
      busy  <= 0;
      data  <= 0;
      valid <= 0;
    end else begin
      sync  <= {sync[0], rx};
      valid <= 0;
      if (!busy) begin
        if (!rxs) begin          // start bit edge
          busy <= 1;
          bitn <= 0;
          cnt  <= DIV / 2;       // sample in the middle of each bit
        end
      end else if (cnt == 0) begin
        cnt <= DIV - 1;
        if (bitn == 0) begin
          if (rxs) busy <= 0;    // false start (glitch)
        end else if (bitn <= 8) begin
          data <= {rxs, data[7:1]};
        end else begin           // stop bit: only accept a properly framed byte
          busy  <= 0;
          valid <= rxs;
        end
        bitn <= bitn + 1;
      end else begin
        cnt <= cnt - 1;
      end
    end
  end
endmodule

module lol_uart_tx #(
    parameter DIV = 87
) (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [7:0] data,
    input  wire       start,     // one-cycle pulse, ignored while busy
    output wire       tx
);
  reg [9:0] shift;               // {stop, data[7:0], start}
  reg [6:0] cnt;
  reg [3:0] left;

  assign tx = (left == 0) ? 1'b1 : shift[0];

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      shift <= 10'h3FF;
      cnt   <= 0;
      left  <= 0;
    end else if (left == 0) begin
      if (start) begin
        shift <= {1'b1, data, 1'b0};
        cnt   <= DIV - 1;
        left  <= 10;
      end
    end else if (cnt == 0) begin
      cnt   <= DIV - 1;
      shift <= {1'b1, shift[9:1]};
      left  <= left - 1;
    end else begin
      cnt <= cnt - 1;
    end
  end
endmodule
