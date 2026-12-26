// Sorties sur les broches du processeur (F1 et G1, K3, K5 : cellules PIOB et PIOD du bord gauche).
// Une BRAM à deux ports par largeur de lecture (9, 4, 2 et 1 bits) : écriture sur un port, lecture sur l'autre
module lane #(parameter W = 9, parameter D = 11)
  (input clk, input we, input [D-1:0] wa, ra, input [W-1:0] d, output reg [W-1:0] q);
  (* ram_style = "block" *) reg [W-1:0] mem [0:(1<<D)-1];
  always @(posedge clk) begin
    if (we) mem[wa] <= d;
    q <= mem[ra];
  end
endmodule

module top(input clk, input spi_miso, output [7:0] led,
           output spi_clk, spi_mosi, spi_csn, lightbulb, uart_tx);
  reg [31:0] s = 1;
  always @(posedge clk) s <= {s[30:0], s[31] ^ s[21] ^ s[1] ^ s[0] ^ spi_miso};
  wire [8:0] a;
  wire [3:0] b;
  wire [1:0] c;
  wire e;
  lane #(9, 11) m9(clk, spi_miso, s[10:0], s[30:20], s[19:11], a);
  lane #(4, 12) m4(clk, spi_miso, s[11:0], s[31:20], s[15:12], b);
  lane #(2, 13) m2(clk, spi_miso, s[12:0], s[31:19], s[14:13], c);
  lane #(1, 14) m1(clk, spi_miso, s[13:0], s[31:18], s[14], e);
  assign led = a[7:0] ^ {b, c, e, a[8]};
  assign {spi_clk, spi_mosi, spi_csn, lightbulb, uart_tx} = s[31:27];
endmodule
