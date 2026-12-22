module top(input clk, output [7:0] led);
  reg [27:0] c = 0;
  always @(posedge clk) c <= c + 1'b1;
  assign led = c[27:20] ^ c[19:12];
endmodule
