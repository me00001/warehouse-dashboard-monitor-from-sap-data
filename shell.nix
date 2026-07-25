{ pkgs ? import <nixpkgs> {} }:

pkgs.mkShell {
  name = "warehouse-dashboard";
  
  buildInputs = [
    pkgs.uv
    pkgs.wkhtmltopdf
  ];
}
