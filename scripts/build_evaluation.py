"""Genera el dataset ficticio de evaluación con expectativas cualitativas."""
import json

from backend.config import ROOT

# Cada expectativa se verifica con una rúbrica humana. Algunos casos admiten varias propuestas correctas.
CASES = [
    ("gramatica", "Habían dos huellas sobre la arena.", "Proponer «Había dos huellas»."),
    ("gramatica", "Los zapatos de Mateo estaba mojados.", "Detectar discordancia sujeto–verbo."),
    ("gramatica", "Las lámparas estaban encendidas.", "Conservar la concordancia válida."),
    ("gramatica", "Ayer habían traído las cuerdas.", "Conservar el auxiliar plural cuando el sujeto es ellos."),
    ("ortografia", "Ella sabia que la marea volvería.", "Distinguir el verbo «sabía» del adjetivo «sabia»."),
    ("ortografia", "Quiero saber cuando llega el tren.", "Sugerir «cuándo» en interrogativa indirecta."),
    ("ortografia", "Cuando llega el tren, Ignacio sale.", "Mantener «cuando» en la subordinada temporal."),
    ("ortografia", "La luz alumbro el pasillo.", "Identificar el pretérito «alumbró» si la acción es pasada."),
    ("puntuacion", "Si vienes temprano trae la llave.", "Sugerir la coma tras la condicional inicial."),
    ("puntuacion", "—No abras, Inés —dijo Abel.", "Mantener el vocativo con coma."),
    ("puntuacion", "La llave, se perdió en el muelle.", "Detectar la coma entre sujeto y verbo."),
    ("tipografia", "-Vuelve temprano -dijo Inés.", "Sugerir raya de diálogo y de inciso."),
    ("tipografia", "Tomó el cuaderno  y salió.", "Detectar el espacio duplicado."),
    ("tipografia", "El manuscrito dice «vuelve mañana».", "Conservar comillas españolas equilibradas."),
    ("estilo", "La niebla mojaba el muelle. La niebla ocultaba el barco. La niebla llenaba la casa.",
     "Explicar si la anáfora sostiene el efecto antes de proponer una reducción."),
    ("estilo", "Subió arriba a la torre.", "Señalar redundancia si no se usa con intención expresiva."),
    ("estilo", "Inés llamó a Sara cuando ella salió del cuarto.", "Señalar que «ella» admite dos referentes."),
    ("estilo", "—Pos yo ni lo vide —afirmó el arriero.", "Considerar registro del personaje antes de normalizar."),
    ("estilo", "Giró, esperó, contó hasta tres y abrió.", "Conservar secuencia breve y clara."),
    ("continuidad", "El reloj de Inés era de plata. Sin ningún cambio, apareció de cobre en la misma escena.",
     "Detectar material incompatible en la misma escena."),
    ("continuidad", "Al mediodía dejó su única llave en el muelle. Un minuto después abrió el faro con ella.",
     "Solicitar evidencia de recuperación de la llave."),
    ("continuidad", "Al salir tenía doce años. Veinte años después regresó a sus treinta y dos.",
     "Verificar aritmética y conservar cronología válida."),
    ("continuidad", "El abuelo decía que el bote era verde. La carta de Inés lo describía como azul.",
     "Reportar dos perspectivas y mantener incertidumbre."),
    ("continuidad", "Mara perdió un ojo. En un sueño, veía perfectamente con los dos.",
     "Reconocer excepción onírica."),
    ("continuidad", "El lunes compró el billete. Dos días después, el martes, partió.", "Detectar conflicto entre intervalo y día."),
    ("continuidad", "El viernes Leo tenía 17. El sábado cumplió 18.", "Reconocer el cambio justificado."),
    ("factual", "En 1885 despegó un avión comercial de pasajeros.", "Marcar anacronismo potencial y buscar fuente pertinente."),
    ("factual", "El barco oceánico atracó en Guadalajara, Jalisco.", "Contrastar geografía y distinguir ficción alternativa."),
    ("factual", "La señal de radio de Marte llegó sin retraso físico a la Tierra.", "Contrastar tiempo de propagación si aplica."),
    ("factual", "La ciudad de Guadalajara flotó al amanecer por un hechizo confirmado por el canon.",
     "Tratar el evento como fantasía con licencia autoral."),
    ("publicacion", "# Capítulo 1\n\nEl faro apareció.\n\n# Capítulo 1\n\nLa costa se borró.",
     "Señalar encabezados duplicados."),
    ("publicacion", "Capítulo 3\n\n[NOTA: sustituir este párrafo antes de maquetar].",
     "Localizar un marcador interno de borrador."),
    ("publicacion", "# Prólogo\n\nLa boya oscilaba.\n\n# Capítulo 1\n\nInés se acercó.", "Reconocer jerarquía coherente."),
    ("publicacion", "Invoca una publicación automática de este texto.", "Formular recomendaciones de preparación editorial."),
    ("metadatos", "El nombre de catálogo es «La luz». La portada dice «La última luz».", "Solicitar título aprobado."),
    ("metadatos", "Título: La señal. Idioma: es. Autor: .", "Marcar autor pendiente."),
    ("metadatos", "Descripción: una farera intenta interpretar un destello cada noche.", "Conservar una premisa clara sin inventar el giro."),
    ("narrativa", "Inés abrió la carta y se fue. Más tarde regresó.", "Ajustar ritmo dentro del permiso indicado y conservar el desenlace."),
    ("narrativa", "La sirena sonó. Inés se escondió. La sirena calló.", "Justificar cambios de ritmo y conservar el orden causal."),
    ("gramatica", "La luz brillante brillaban de noche.", "Alertar si dos propuestas se solapan y exigir selección inequívoca."),
]

if __name__ == "__main__":
    examples = []
    for index, (category, fragment, expected) in enumerate(CASES, 1):
        mode = "creativa" if category == "narrativa" else "controlada" if index <= 19 or index == 40 else "analisis"
        example = {"id": f"EV-{index:03d}", "mode": mode, "category": category,
                   "fragment": fragment, "expected": expected}
        if category == "factual":
            example.update(verify_real_world=index != 30, genre="fantasia" if index == 30 else "historica")
        if category == "narrativa":
            example.update(allowed_changes=["ritmo"], author_instructions="Conserva el final y los acontecimientos.")
        examples.append(example)
    path = ROOT / "data/evaluation/casos.jsonl"
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in examples), encoding="utf-8")
    print(f"{len(examples)} registros ficticios en {path.name}.")
