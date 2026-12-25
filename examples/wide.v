// Multiplexeurs larges dont la sélection sort elle-même d'un multiplexeur large (une fonction
// développée jusqu'aux bascules aurait des centaines de variables), BRAM écrites en mode NORMAL
module top(input clk, input spi_mosi, input spi_miso, output [7:0] led, output spi_clk);
  reg [255:0] s = 1;
  always @(posedge clk) s <= {s[254:0], s[255] ^ s[253] ^ s[250] ^ s[245] ^ spi_mosi};
  wire [2:0] a, b, c;
  genvar i;
  generate for (i = 0; i < 3; i = i + 1) begin : m
    wire [31:0] w0 = s[32*i +: 32], w1 = s[32*i+96 +: 32], w2 = {s[16*i+192 +: 16], s[16*i+7 +: 16]};
    assign a[i] = w0[s[4:0]];
    assign b[i] = w1[{a, s[6:5]}];
    assign c[i] = w2[{b, a[1:0]}];
  end endgenerate
  reg [7:0] r;
  generate for (i = 0; i < 6; i = i + 1) begin : ram
    reg mem [0:16383];
    reg q;
    always @(posedge clk)        // un seul port, lecture figée pendant l'écriture : mode NORMAL
      if (spi_miso) mem[s[13:0]] <= s[20 + i];
      else q <= mem[s[13:0]];
    always @(posedge clk) r[i] <= q ^ c[i % 3];
  end endgenerate
  always @(posedge clk) r[7:6] <= {^c, ^b};
  assign led = r;
  assign spi_clk = ^a;
endmodule
