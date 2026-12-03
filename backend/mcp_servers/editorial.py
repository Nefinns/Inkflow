from mcp.server.fastmcp import FastMCP

from backend import tools

server = FastMCP("inkflow_editorial")
for tool in (tools.calcular_estadisticas, tools.detectar_repeticiones, tools.buscar_menciones,
             tools.comparar_atributos, tools.validar_estructura, tools.validar_metadatos):
    server.add_tool(tool)

if __name__ == "__main__":
    server.run(transport="stdio")
