// multiplieurs MULT18X18D : produit 32x32 découpé, produit signé court, registres en logique
module top(input clk, input spi_mosi, input spi_miso, output reg [7:0] led, output spi_clk);
  reg [31:0] a = 0, b = 32'h9e3779b9;
  always @(posedge clk) begin
    a <= a + 1'b1 + spi_miso;
    b <= {b[30:0], b[31] ^ b[21] ^ b[1] ^ b[0] ^ spi_mosi};
  end
  reg [63:0] p;
  reg signed [17:0] s;
  always @(posedge clk) begin
    p <= a * b;
    s <= $signed(a[8:0]) * $signed(b[8:0]);
    led <= p[7:0] ^ p[15:8] ^ p[23:16] ^ p[31:24] ^ p[39:32] ^ p[47:40] ^ p[55:48] ^ p[63:56] ^ s[7:0] ^ s[15:8];
  end
  assign spi_clk = ^s[17:16];
endmodule
