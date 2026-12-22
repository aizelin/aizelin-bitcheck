// BRAM initialisée, RAM distribuée, multiplexeurs larges, retenue, reset
module top(input clk, input spi_mosi, input spi_miso, output [7:0] led, output spi_clk);
  reg [10:0] a = 0;
  reg [17:0] rom [0:1023];
  integer i;
  initial for (i = 0; i < 1024; i = i + 1) rom[i] = (i * 40503) ^ (i >> 3);
  reg [17:0] q;
  always @(posedge clk) begin
    if (spi_miso) a <= 0; else a <= a + 1'b1;
    q <= rom[a[9:0]];
  end
  reg [3:0] dram [0:15];
  always @(posedge clk) if (spi_mosi) dram[a[3:0]] <= q[3:0];
  reg [7:0] r;
  wire [15:0] w = q[15:0];
  always @(posedge clk) r <= {dram[q[7:4]], w[a[3:0]], ^{q, a}, q[17] & (a == 11'h5a5), q[16] | a[10]};
  assign led = r;
  assign spi_clk = a < q[10:0];
endmodule
