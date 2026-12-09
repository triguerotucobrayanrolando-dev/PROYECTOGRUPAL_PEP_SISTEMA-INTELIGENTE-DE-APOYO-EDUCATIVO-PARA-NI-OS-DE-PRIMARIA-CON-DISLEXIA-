#!/usr/bin/env python3
"""LECTOAI 4.1 - Adventure World (Python stdlib + SQLite)."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
import threading
import unicodedata
import webbrowser
import notifications as notices
from datetime import datetime, timezone
from contextlib import contextmanager
from http import HTTPStatus
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any
from urllib.parse import unquote
from wsgiref.simple_server import WSGIServer, make_server, WSGIRequestHandler
from socketserver import ThreadingMixIn

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("LECTOAI_DATA_DIR", BASE_DIR / "data"))
DB_PATH = DATA_DIR / "lectoai.sqlite3"
PORT = int(os.environ.get("PORT", "8000"))
HOST = os.environ.get("HOST", "127.0.0.1")
SESSION_TTL = 7 * 24 * 60 * 60
PBKDF2_ITERATIONS = 310_000
MAX_BODY = 64 * 1024
COOKIE_SECURE = os.environ.get("LECTOAI_COOKIE_SECURE", "0") == "1"
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
GRADE_OPTIONS = {"1ro de primaria", "2do de primaria", "3ro de primaria", "4to de primaria", "5to de primaria", "6to de primaria"}
LEVELS = {"basic": "Básico", "intermediate": "Intermedio", "advanced": "Avanzado"}
LOGIN_FAILURES: dict[str, list[float]] = {}
LOGIN_LOCK = threading.Lock()
CHILD_NAME_LOCK = threading.Lock()

SKILLS = [
    {"id": "letters", "name": "Reconocimiento de letras", "short": "Letras", "emoji": "🔤", "desc": "Identifica y diferencia letras."},
    {"id": "sounds", "name": "Letras y sonidos", "short": "Sonidos", "emoji": "🔊", "desc": "Relaciona grafemas con sus sonidos."},
    {"id": "phonology", "name": "Conciencia fonológica", "short": "Conciencia fonológica", "emoji": "👂", "desc": "Reconoce sonidos al inicio y al final de las palabras."},
    {"id": "syllables", "name": "Reconocimiento de sílabas", "short": "Sílabas", "emoji": "🧩", "desc": "Identifica, separa y une sílabas."},
    {"id": "words", "name": "Decodificación de palabras", "short": "Palabras", "emoji": "🧠", "desc": "Relaciona palabras con imágenes y significados."},
    {"id": "reading", "name": "Práctica de lectura", "short": "Lectura", "emoji": "📖", "desc": "Lee frases breves y comprende su contenido."},
    {"id": "writing", "name": "Escritura y ortografía", "short": "Escritura", "emoji": "✏️", "desc": "Forma palabras y practica su escritura."},
]


def C(qid, emoji, prompt, options, answer, hint, explain, read_text=None, read_chunks=None):
    q = {"id": qid, "type": "choice", "emoji": emoji, "prompt": prompt, "options": options, "answer": answer, "hint": hint, "explain": explain}
    if read_text: q["readText"] = read_text
    if read_chunks: q["readChunks"] = read_chunks
    return q


def T(qid, emoji, prompt, answer, hint, explain, read_text=None, read_chunks=None):
    q = {"id": qid, "type": "text", "emoji": emoji, "prompt": prompt, "options": [], "answer": answer, "hint": hint, "explain": explain}
    if read_text: q["readText"] = read_text
    if read_chunks: q["readChunks"] = read_chunks
    return q


def O(qid, emoji, prompt, tokens, answer, hint, explain):
    return {"id": qid, "type": "order", "emoji": emoji, "prompt": prompt, "options": [], "tokens": tokens, "answer": answer, "hint": hint, "explain": explain}

def M(qid, emoji, prompt, pairs, hint, explain):
    """A tap-to-match minigame. Correct answer order is defined by the left column."""
    clean_pairs = [{"left": str(left), "right": str(right)} for left, right in pairs]
    answer = "".join(pair["left"] + pair["right"] for pair in clean_pairs)
    return {"id": qid, "type": "match", "emoji": emoji, "prompt": prompt,
            "options": [], "tokens": [], "pairs": clean_pairs,
            "answer": answer, "hint": hint, "explain": explain}

# Four activities per level and skill. Correct answers remain on the server.
QUESTION_BANK: dict[str, dict[str, list[dict[str, Any]]]] = {
 "letters": {
  "basic": [
   C("le-b1","🔎","Encuentra la letra M.",["N","M","W","A"],"M","La M aparece al inicio de “mamá”.","¡Muy bien! M es la primera letra de mamá."),
   C("le-b2","🔤","¿Cuál de estas letras es la B?",["P","B","D","R"],"B","La B tiene una línea recta y dos curvas.","¡Correcto! Reconociste la B."),
   C("le-b3","🌟","¿Cuál es la letra minúscula de A?",["a","o","e","u"],"a","Es la misma letra, pero más pequeña.","¡Así es! La minúscula de A es a."),
   C("le-b4","☀️","¿Con qué letra comienza SOL?",["S","L","O","M"],"S","Escucha el primer sonido: sssol.","¡Muy bien! SOL comienza con S."),
   M("le-b5","🔤","Une cada letra con una palabra que comienza con ella.",[('M', 'MESA'), ('S', 'SOL'), ('P', 'PATO')],"Escucha el primer sonido de cada palabra.","¡Muy bien! Cada letra corresponde al inicio de una palabra."),
  ],
  "intermediate": [
   C("le-i1","🔍","¿Qué letra es diferente? b – b – d – b",["b","d","p","q"],"d","Observa la dirección del palito y la curva.","¡Correcto! La diferente es d."),
   C("le-i2","🏡","Completa: _ESA = MESA",["M","P","T","S"],"M","La palabra nombra un mueble.","¡Muy bien! MESA comienza con M."),
   C("le-i3","🪞","Selecciona la minúscula de R.",["r","n","v","s"],"r","Busca la forma pequeña de la letra R.","¡Correcto! La minúscula es r."),
   O("le-i4","🧩","Ordena las letras para formar PAN.",["N","P","A"],"PAN","Di la palabra y escucha sus tres sonidos.","¡Excelente! Las letras forman PAN."),
   M("le-i5","🪞","Une cada letra mayúscula con su minúscula.",[('A', 'a'), ('B', 'b'), ('D', 'd')],"Las dos formas representan la misma letra.","¡Correcto! Encontraste las formas minúsculas."),
  ],
  "advanced": [
   C("le-a1","🧠","¿Qué palabra comienza con la misma letra que BARCO?",["Bota","Casa","Dado","Foca"],"Bota","Busca otra palabra que comience con B.","¡Correcto! BARCO y BOTA comienzan con B."),
   T("le-a2","✏️","Escribe la última letra de SOL.","L","Di SOL lentamente y escucha el sonido final.","¡Muy bien! SOL termina con L."),
   O("le-a3","🌙","Ordena las letras para formar LUNA.",["U","L","A","N"],"LUNA","Empieza por L y termina con A.","¡Excelente! Formaste LUNA."),
   C("le-a4","🌼","¿Qué letra falta en _LOR para formar FLOR?",["F","P","T","C"],"F","La palabra nombra una parte de una planta.","¡Así es! FLOR comienza con F."),
   M("le-a5","🌼","Une cada palabra con su letra inicial.",[('RANA', 'R'), ('BOTA', 'B'), ('FLOR', 'F')],"Di cada palabra lentamente y escucha su primer sonido.","¡Excelente! Reconociste las letras iniciales."),
  ]
 },
 "sounds": {
  "basic": [
   C("so-b1","🔊","¿Qué letra representa el sonido inicial de SOL?",["S","M","L","P"],"S","Alarga el primer sonido: sssol.","¡Correcto! SOL comienza con S."),
   C("so-b2","🐸","¿Con qué letra comienza RANA?",["L","R","M","T"],"R","Di despacio: rrr-ana.","¡Muy bien! RANA comienza con R."),
   C("so-b3","🌙","¿Qué sonido escuchas al inicio de LUNA?",["N","L","U","A"],"L","Escucha el primer sonido de la palabra.","¡Correcto! LUNA comienza con L."),
   C("so-b4","🧸","¿Qué letra escuchas al inicio de MESA?",["M","S","A","E"],"M","Mmmm… MESA.","¡Muy bien! MESA comienza con M."),
   M("so-b5","🎧","Une el sonido inicial con la palabra que lo contiene.",[('/m/', 'MESA'), ('/s/', 'SOL'), ('/p/', 'PATO')],"Pronuncia el sonido y luego la palabra.","¡Muy bien! Relacionaste sonidos y palabras."),
  ],
  "intermediate": [
   C("so-i1","🐟","¿Qué palabra termina con el sonido /l/?",["Sol","Casa","Pato","Mesa"],"Sol","Escucha el último sonido de cada palabra.","¡Correcto! SOL termina con /l/."),
   C("so-i2","🍇","¿Cuál comienza con el mismo sonido que UVA?",["Uno","Mesa","Sapo","Luna"],"Uno","UVA y UNO comienzan con el sonido /u/.","¡Muy bien! UNO comienza con /u/."),
   C("so-i3","🚲","¿Qué palabra comienza con /p/?",["Pato","Gato","Luna","Foca"],"Pato","Busca el sonido que haces al juntar los labios y soltarlos.","¡Correcto! PATO comienza con /p/."),
   C("so-i4","🎈","¿Cuál termina con el sonido /s/?",["Lápiz","Flor","Sol","Casa"],"Lápiz","Escucha el sonido final de LÁPIZ.","¡Correcto! LÁPIZ termina con el sonido /s/."),
   M("so-i5","🔔","Une cada palabra con su sonido final.",[('SOL', '/l/'), ('PAN', '/n/'), ('MAR', '/r/')],"Escucha el último sonido de cada palabra.","¡Correcto! Identificaste los sonidos finales."),
  ],
  "advanced": [
   T("so-a1","🎧","Escribe la letra final de MAR.","R","Di MAR lentamente y escucha el último sonido.","¡Correcto! MAR termina con R."),
   C("so-a2","🦋","¿Qué palabra tiene el mismo sonido inicial que CHOCOLATE?",["Chico","Silla","Gato","Taza"],"Chico","Escucha el sonido /ch/ al principio.","¡Muy bien! CHICO comienza con el mismo sonido."),
   C("so-a3","🐘","¿Qué palabra comienza con un sonido diferente?",["Foca","Faro","Falda","Dado"],"Dado","Compara el primer sonido de cada palabra.","¡Correcto! DADO comienza con /d/."),
   T("so-a4","🔔","Escribe el sonido/letra inicial de TREN.","T","Escucha: t-t-tren.","¡Excelente! TREN comienza con T."),
   M("so-a5","🎵","Une cada sonido inicial con una palabra.",[('/f/', 'FOCA'), ('/g/', 'GATO'), ('/t/', 'TAZA')],"Repite el primer sonido de cada palabra.","¡Excelente! Reconociste los sonidos iniciales."),
  ]
 },
 "phonology": {
  "basic": [
   C("ph-b1","🍎","¿Cuál palabra empieza con el sonido /m/?",["Mesa","Sapo","Luna","Pato"],"Mesa","Di cada palabra despacio y escucha el primer sonido.","¡Bien! MESA empieza con /m/."),
   C("ph-b2","🐟","¿Cuál empieza con el mismo sonido que FOCA?",["Faro","Dado","Gato","Luna"],"Faro","Busca otra palabra que comience con /f/.","¡Excelente! FOCA y FARO empiezan con /f/."),
   C("ph-b3","🌻","¿Cuál empieza con el sonido /s/?",["Sol","Nube","Rana","Mesa"],"Sol","Escucha el primer sonido de SOL.","¡Correcto! SOL empieza con /s/."),
   C("ph-b4","🐱","¿Cuál empieza con un sonido diferente?",["Casa","Cama","Copa","Luna"],"Luna","Compara los sonidos iniciales.","¡Muy bien! LUNA empieza con un sonido diferente."),
   M("ph-b5","👂","Une cada palabra con su sonido inicial.",[('MESA', '/m/'), ('SOL', '/s/'), ('PATO', '/p/')],"Escucha cómo empieza cada palabra.","¡Muy bien! Identificaste los sonidos iniciales."),
  ],
  "intermediate": [
   C("ph-i1","🐱","¿Qué palabra termina con el sonido /l/?",["Sol","Casa","Pato","Mesa"],"Sol","Escucha el último sonido.","¡Correcto! SOL termina con /l/."),
   C("ph-i2","🎵","¿Qué palabra rima con CASA?",["Taza","Perro","Flor","Sol"],"Taza","Las palabras que riman tienen un final parecido.","¡Muy bien! CASA y TAZA riman."),
   C("ph-i3","🧃","¿Cuántas partes sonoras tiene MESA al separarla en sílabas?",["1","2","3","4"],"2","Di ME-SA dando una palmada por cada parte.","¡Correcto! ME-SA tiene dos sílabas."),
   C("ph-i4","🚂","¿Qué palabra empieza con el mismo sonido que TREN?",["Taza","Foca","Gato","Luna"],"Taza","Escucha el sonido inicial /t/.","¡Bien! TREN y TAZA empiezan con /t/."),
   M("ph-i5","🎶","Une cada palabra con otra que rima.",[('CASA', 'TAZA'), ('GATO', 'PATO'), ('CAMINO', 'VECINO')],"Las palabras que riman tienen un final parecido.","¡Correcto! Encontraste las rimas."),
  ],
  "advanced": [
   T("ph-a1","👂","Escribe la primera letra del sonido inicial de FLOR.","F","Alarga el primer sonido: ffffflor.","¡Correcto! FLOR comienza con F."),
   C("ph-a2","🎶","¿Qué palabra rima con CAMINO?",["Vecino","Casa","Pato","Flor"],"Vecino","Escucha el final: -ino.","¡Muy bien! CAMINO y VECINO riman."),
   C("ph-a3","🗣️","¿Qué palabra tiene tres sílabas?",["Mariposa","Sol","Pan","Ventana"],"Ventana","Separa: ven-ta-na. Cuenta las partes.","¡Correcto! VEN-TA-NA tiene tres sílabas."),
   C("ph-a4","🧠","¿Qué sonido escuchas al final de PAN?",["/p/","/a/","/n/","/m/"],"/n/","Di PAN y escucha el sonido final.","¡Correcto! PAN termina con /n/."),
   M("ph-a5","🧠","Une cada palabra con su número de sílabas.",[('SOL', '1'), ('CAMINO', '3'), ('MARIPOSA', '4')],"Separa cada palabra en partes y cuenta las palmadas.","¡Excelente! Contaste las sílabas de cada palabra."),
  ]
 },
 "syllables": {
  "basic": [
   C("sy-b1","🧩","Completa: MA + ___ = MANO.",["NO","SA","LA","PA"],"NO","Di la palabra completa: MA-NO.","¡Muy bien! MA + NO forma MANO."),
   C("sy-b2","🦋","¿Cuántas sílabas tiene MARIPOSA?",["2","3","4","5"],"4","Separa: ma-ri-po-sa.","¡Correcto! MARIPOSA tiene cuatro sílabas."),
   C("sy-b3","🌻","¿Qué sílaba forma el inicio de MESA?",["ME","SA","MA","SO"],"ME","Escucha la primera parte: ME-SA.","¡Así es! MESA comienza con ME."),
   O("sy-b4","🧱","Une las sílabas para formar CASA.",["SA","CA"],"CASA","La palabra comienza con CA.","¡Excelente! CA + SA forma CASA."),
   M("sy-b5","🧩","Une cada palabra con sus sílabas.",[('CASA', 'CA-SA'), ('MESA', 'ME-SA'), ('PATO', 'PA-TO')],"Di la palabra dando una palmada por cada parte.","¡Muy bien! Separaste las palabras en sílabas."),
  ],
  "intermediate": [
   O("sy-i1","🦋","Ordena las sílabas para formar MARIPOSA.",["PO","MA","SA","RI"],"MARIPOSA","Empieza por MA y termina en SA.","¡Muy bien! MA-RI-PO-SA forma MARIPOSA."),
   C("sy-i2","🚀","¿Cuántas sílabas tiene PELOTA?",["2","3","4","5"],"3","Separa: PE-LO-TA.","¡Correcto! PELOTA tiene tres sílabas."),
   C("sy-i3","🍅","¿Qué sílaba falta? TO - MA - ___ = TOMATE",["TE","TA","TI","TO"],"TE","Di la palabra por partes: TO-MA-TE.","¡Muy bien! La última sílaba es TE."),
   O("sy-i4","🐢","Ordena las sílabas para formar TORTUGA.",["TU","TOR","GA"],"TORTUGA","Comienza con TOR y termina con GA.","¡Excelente! TOR-TU-GA forma TORTUGA."),
   M("sy-i5","🧱","Une cada palabra con su número de sílabas.",[('PELOTA', '3'), ('VENTANA', '3'), ('MARIPOSA', '4')],"Separa las palabras en voz alta y cuenta sus partes.","¡Correcto! Contaste las sílabas."),
  ],
  "advanced": [
   T("sy-a1","✏️","Escribe cuántas sílabas tiene la palabra ELEFANTE.","4","Separa: E-LE-FAN-TE.","¡Correcto! ELEFANTE tiene cuatro sílabas."),
   O("sy-a2","🧩","Ordena las sílabas para formar CAMISETA.",["SE","CA","TA","MI"],"CAMISETA","Empieza por CA y termina por TA.","¡Muy bien! CA-MI-SE-TA forma CAMISETA."),
   C("sy-a3","🎈","¿Qué palabra tiene dos sílabas?",["Mariposa","Ventana","Casa","Sol"],"Casa","Separa CA-SA y cuenta las dos partes.","¡Correcto! CA-SA tiene dos sílabas."),
   C("sy-a4","📚","¿Cuál es la separación correcta de CAMINO?",["CA-MI-NO","CAM-I-NO","CA-MIN-O","C-A-MINO"],"CA-MI-NO","Pronuncia CA-MI-NO lentamente.","¡Correcto! CAMINO se separa CA-MI-NO."),
   M("sy-a5","📚","Une cada palabra con su separación correcta.",[('CAMISETA', 'CA-MI-SE-TA'), ('ELEFANTE', 'E-LE-FAN-TE'), ('TORTUGA', 'TOR-TU-GA')],"Pronuncia despacio cada palabra.","¡Excelente! Separaste las palabras correctamente."),
  ]
 },
 "words": {
  "basic": [
   C("wo-b1","🍌","¿Qué palabra corresponde a esta imagen?",["Manzana","Banana","Naranja","Pera"],"Banana","Es una fruta amarilla y alargada.","¡Muy bien! Es una BANANA."),
   C("wo-b2","🏠","Selecciona la palabra que nombra la imagen.",["Mesa","Casa","Cama","Taza"],"Casa","Es el lugar donde vivimos.","¡Correcto! La palabra es CASA."),
   C("wo-b3","🐶","¿Qué palabra corresponde al dibujo?",["Gato","Pato","Perro","Loro"],"Perro","Es un animal que puede ladrar.","¡Excelente! Es un PERRO."),
   C("wo-b4","🌞","¿Qué palabra nombra esta imagen?",["Luna","Sol","Nube","Flor"],"Sol","Nos da luz durante el día.","¡Muy bien! Es el SOL."),
   M("wo-b5","🐾","Une cada palabra con su significado.",[('PERRO', 'Animal que puede ladrar'), ('CASA', 'Lugar donde vivimos'), ('SOL', 'Da luz durante el día')],"Piensa en qué es cada cosa.","¡Muy bien! Relacionaste palabras y significados."),
  ],
  "intermediate": [
   C("wo-i1","🐝","¿Qué palabra corresponde al sonido “abeja”?",["Abeja","Oveja","Avispa","Araña"],"Abeja","Es un insecto que produce miel.","¡Correcto! Es una ABEJA."),
   C("wo-i2","🚲","¿Cuál palabra nombra un medio de transporte?",["Nube","Bicicleta","Manzana","Ventana"],"Bicicleta","Tiene dos ruedas y pedales.","¡Muy bien! BICICLETA es un transporte."),
   C("wo-i3","🐦","¿Cuál es una palabra que nombra un animal?",["Cantar","Pájaro","Azul","Rápido"],"Pájaro","Piensa en un ser vivo que tiene plumas.","¡Correcto! PÁJARO nombra un animal."),
   T("wo-i4","✏️","Escribe una palabra de cuatro letras que nombra el lugar donde vivimos.","CASA","Comienza con C y es el lugar donde vive una familia.","¡Muy bien! Escribiste CASA."),
   M("wo-i5","💡","Une cada palabra con otra de significado parecido.",[('ALEGRE', 'CONTENTO'), ('RÁPIDO', 'VELOZ'), ('BONITO', 'HERMOSO')],"Busca palabras que expresen una idea similar.","¡Correcto! Encontraste palabras parecidas."),
  ],
  "advanced": [
   C("wo-a1","🧠","¿Cuál palabra tiene un significado parecido a ALEGRE?",["Contento","Enojado","Cansado","Lejos"],"Contento","Busca una palabra que exprese felicidad.","¡Correcto! ALEGRE y CONTENTO tienen significados parecidos."),
   C("wo-a2","📚","¿Cuál palabra es lo contrario de GRANDE?",["Enorme","Pequeño","Alto","Ancho"],"Pequeño","Piensa en algo de tamaño reducido.","¡Muy bien! PEQUEÑO es lo contrario de GRANDE."),
   T("wo-a3","✏️","Escribe el plural de FLOR.","FLORES","Para hablar de más de una flor, cambia la palabra.","¡Correcto! El plural es FLORES."),
   C("wo-a4","🦋","¿Cuál palabra está relacionada con la categoría FRUTAS?",["Pera","Silla","Lápiz","Zapato"],"Pera","Es un alimento que crece en una planta.","¡Muy bien! PERA es una fruta."),
   M("wo-a5","🗂️","Une cada palabra con su categoría.",[('PERA', 'FRUTA'), ('PATO', 'ANIMAL'), ('SILLA', 'OBJETO')],"Piensa en el grupo al que pertenece cada palabra.","¡Excelente! Clasificaste las palabras."),
  ]
 },
 "reading": {
  "basic": [
   C("re-b1","📖","Lee la oración y responde: ¿Qué mira Luna?",["El sol","La luna","Una flor","Un árbol"],"La luna","Busca qué palabra aparece después de “mira la”.","¡Muy bien! Luna mira la luna.","Luna mira la luna.","Lu-na mi-ra la lu-na."),
   C("re-b2","🐦","Lee: “El pájaro está en el árbol”. ¿Dónde está?",["En el agua","En el árbol","En la casa","En el suelo"],"En el árbol","La respuesta está al final de la oración.","¡Correcto! Está en el árbol.","El pájaro está en el árbol.","El pá-ja-ro es-tá en el ár-bol."),
   C("re-b3","☀️","Lee: “Hoy hace sol y Ana juega”. ¿Qué tiempo hace?",["Lluvia","Nieve","Sol","Viento"],"Sol","Identifica la palabra que nombra el clima.","¡Excelente comprensión! Hace sol.","Hoy hace sol y Ana juega.","Hoy ha-ce sol y A-na jue-ga."),
   C("re-b4","🐱","Lee: “Mimi tiene un gato”. ¿Qué animal tiene Mimi?",["Un perro","Un gato","Un pez","Un loro"],"Un gato","Busca el nombre del animal en la oración.","¡Muy bien! Mimi tiene un gato.","Mimi tiene un gato.","Mi-mi tie-ne un ga-to."),
   M("re-b5","📖","Une cada personaje con lo que hace.",[('LUNA', 'Mira la luna'), ('PEDRO', 'Riega las plantas'), ('MIMI', 'Tiene un gato')],"Busca en cada oración el nombre y su acción.","¡Muy bien! Comprendiste las oraciones."),
  ],
  "intermediate": [
   C("re-i1","🌳","Lee: “Pedro riega las plantas cada mañana”. ¿Qué hace Pedro?",["Riega las plantas","Pinta la casa","Lava el auto","Lee un cuento"],"Riega las plantas","Busca el verbo que indica la acción.","¡Correcto! Pedro riega las plantas.","Pedro riega las plantas cada mañana.","Pe-dro rie-ga las plan-tas ca-da ma-ña-na."),
   C("re-i2","🍎","Lee: “Ana comparte una manzana con Luis”. ¿Con quién comparte?",["Con Pedro","Con Luis","Con María","Sola"],"Con Luis","El nombre aparece al final de la oración.","¡Muy bien! Comparte con Luis.","Ana comparte una manzana con Luis.","A-na com-par-te u-na man-za-na con Luis."),
   C("re-i3","🚲","Lee: “La bicicleta roja está junto a la puerta”. ¿De qué color es?",["Azul","Verde","Roja","Amarilla"],"Roja","Busca la palabra que describe a la bicicleta.","¡Correcto! La bicicleta es roja.","La bicicleta roja está junto a la puerta.","La bi-ci-cle-ta ro-ja es-tá jun-to a la puer-ta."),
   C("re-i4","🌧️","Lee: “Como llueve, Marta usa un paraguas”. ¿Por qué usa paraguas?",["Porque hace sol","Porque llueve","Porque hace frío","Porque es de noche"],"Porque llueve","La primera parte explica la razón.","¡Excelente! Usa paraguas porque llueve.","Como llueve, Marta usa un paraguas.","Co-mo llue-ve Mar-ta u-sa un pa-ra-guas."),
   M("re-i5","🔎","Une cada pregunta con su respuesta.",[('¿Con quién comparte Ana?', 'Con Luis'), ('¿Qué hace Pedro?', 'Riega las plantas'), ('¿Por qué usa paraguas Marta?', 'Porque llueve')],"Recuerda leer la oración completa.","¡Correcto! Encontraste la información."),
  ],
  "advanced": [
   C("re-a1","📚","Lee: “Tomás guardó sus libros después de estudiar”. ¿Cuándo los guardó?",["Antes de estudiar","Después de estudiar","Al despertar","Durante el almuerzo"],"Después de estudiar","Observa la palabra “después”.","¡Correcto! Los guardó después de estudiar.","Tomás guardó sus libros después de estudiar.","To-más guar-dó sus li-bros des-pués de es-tu-diar."),
   C("re-a2","🌱","Lee: “La semilla recibió agua y luz, por eso creció”. ¿Qué ayudó a crecer?",["Agua y luz","Piedras y arena","Viento y frío","Papel y tinta"],"Agua y luz","La respuesta está antes de “por eso”.","¡Muy bien! El agua y la luz ayudaron a crecer.","La semilla recibió agua y luz, por eso creció.","La se-mi-lla re-ci-bió a-gua y luz, por e-so cre-ció."),
   C("re-a3","🐢","Lee: “Aunque iba despacio, la tortuga llegó a la meta”. ¿Qué ocurrió?",["No llegó","Llegó a la meta","Se perdió","Se quedó dormida"],"Llegó a la meta","La oración dice que llegó, aunque iba despacio.","¡Correcto! La tortuga llegó a la meta.","Aunque iba despacio, la tortuga llegó a la meta.","Aun-que i-ba des-pa-cio la tor-tu-ga lle-gó a la me-ta."),
   T("re-a4","✏️","Escribe quién protagoniza esta oración: “Camila prepara una torta”.","CAMILA","Busca el nombre propio al comienzo de la oración.","¡Muy bien! La protagonista es CAMILA.","Camila prepara una torta.","Ca-mi-la pre-pa-ra u-na tor-ta."),
   M("re-a5","🧠","Une cada conector con la idea que expresa.",[('PORQUE', 'Causa'), ('DESPUÉS', 'Orden temporal'), ('AUNQUE', 'Contraste')],"Piensa qué relación indica cada palabra.","¡Excelente! Reconociste las relaciones entre ideas."),
  ]
 },
 "writing": {
  "basic": [
   O("wr-b1","🔠","Ordena las letras para formar SOL.",["O","S","L"],"SOL","Comienza con S y termina con L.","¡Muy bien! Las letras forman SOL."),
   C("wr-b2","✏️","Completa la palabra CA__A.",["SA","MA","TA","PA"],"SA","Es un lugar donde vivimos: CA-SA.","¡Correcto! La palabra es CASA."),
   C("wr-b3","🌼","¿Cuál está escrita correctamente?",["FLORE","FLOR","FROL","FORL"],"FLOR","Piensa en la palabra que nombra esta planta.","¡Excelente! FLOR está escrita correctamente."),
   T("wr-b4","📝","Escribe la palabra que se forma: PA + TO.","PATO","Une las dos sílabas sin dejar espacio.","¡Muy bien! PA + TO forma PATO."),
   M("wr-b5","✍️","Une cada combinación de sílabas con la palabra que forma.",[('PA + TO', 'PATO'), ('CA + SA', 'CASA'), ('ME + SA', 'MESA')],"Junta las sílabas sin dejar espacios.","¡Muy bien! Formaste palabras."),
  ],
  "intermediate": [
   O("wr-i1","🧩","Ordena las letras para formar MESA.",["S","M","A","E"],"MESA","Empieza con M y termina con A.","¡Correcto! Formaste MESA."),
   T("wr-i2","✏️","Escribe la palabra que completa: PELO__.","TA","La palabra completa es un objeto para jugar: PE-LO-TA.","¡Muy bien! La sílaba final es TA."),
   C("wr-i3","📚","¿Cuál oración está escrita correctamente?",["El gato duerme.","El gato duerme","el Gato duerme.","El gato duerme.."],"El gato duerme.","Recuerda comenzar con mayúscula y terminar con un punto.","¡Excelente! La oración está bien escrita."),
   O("wr-i4","🦋","Ordena las sílabas para formar MARIPOSA.",["PO","MA","SA","RI"],"MARIPOSA","Empieza por MA y termina por SA.","¡Muy bien! Escribiste MARIPOSA."),
   M("wr-i5","📝","Une cada palabra incompleta con la parte que falta.",[('PELO__', 'TA'), ('CA__A', 'SA'), ('FLO__', 'R')],"Lee la palabra y descubre qué letras faltan.","¡Correcto! Completaste las palabras."),
  ],
  "advanced": [
   T("wr-a1","✍️","Escribe el plural de FLOR.","FLORES","Para hablar de más de una flor, usamos el plural.","¡Correcto! FLORES es el plural de FLOR."),
   T("wr-a2","📝","Escribe correctamente la palabra: VENTANA.","VENTANA","Tiene siete letras y comienza con V.","¡Muy bien! Escribiste VENTANA."),
   O("wr-a3","🧠","Ordena las letras para formar CAMINO.",["M","C","O","A","N","I"],"CAMINO","Comienza con C y termina con O.","¡Excelente! Formaste CAMINO."),
   T("wr-a4","📖","Escribe la palabra que completa: “El pájaro vuela por el ____”.","CIELO","Es el espacio azul que vemos sobre nosotros.","¡Muy bien! La palabra es CIELO."),
   M("wr-a5","🏅","Une cada palabra con su plural.",[('FLOR', 'FLORES'), ('PAPEL', 'PAPELES'), ('LUZ', 'LUCES')],"Piensa cómo cambia cada palabra cuando hay más de una.","¡Excelente! Formaste los plurales."),
  ]
 }
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 15000")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def make_student_code(con) -> str:
    for _ in range(100):
        code = f"LEC-{secrets.randbelow(900000) + 100000}"
        if not con.execute("SELECT 1 FROM children WHERE student_code=?", (code,)).fetchone():
            return code
    raise RuntimeError("No se pudo generar un código de estudiante único.")


def normalize_student_name(value: str) -> str:
    """Normalize a student's display name for easy, case/accent-insensitive entry."""
    raw = " ".join(str(value or "").strip().split())
    decomposed = unicodedata.normalize("NFKD", raw).casefold()
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def init_db() -> None:
    with db() as con:
        con.execute("PRAGMA journal_mode = WAL")
        con.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guardian_name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS children (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            parent_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            age INTEGER NOT NULL CHECK(age BETWEEN 6 AND 12),
            grade TEXT NOT NULL,
            student_code TEXT,
            pin_hash TEXT,
            preferences_json TEXT NOT NULL DEFAULT '{}',
            consent_confirmed INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_children_parent ON children(parent_id);
        CREATE TABLE IF NOT EXISTS sessions (
            token_hash TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            active_child_id INTEGER REFERENCES children(id) ON DELETE SET NULL,
            role TEXT NOT NULL DEFAULT 'parent',
            csrf_token TEXT NOT NULL,
            expires_at INTEGER NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_sessions_expiry ON sessions(expires_at);
        CREATE TABLE IF NOT EXISTS activity_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            child_id INTEGER NOT NULL REFERENCES children(id) ON DELETE CASCADE,
            skill_id TEXT NOT NULL,
            level TEXT NOT NULL DEFAULT 'basic',
            total_questions INTEGER NOT NULL,
            correct_answers INTEGER NOT NULL DEFAULT 0,
            accuracy INTEGER NOT NULL DEFAULT 0,
            points_earned INTEGER NOT NULL DEFAULT 0,
            stars_earned INTEGER NOT NULL DEFAULT 0,
            hints_used INTEGER NOT NULL DEFAULT 0,
            retry_count INTEGER NOT NULL DEFAULT 0,
            started_at TEXT NOT NULL,
            completed_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_activity_child ON activity_sessions(child_id, completed_at);
        CREATE TABLE IF NOT EXISTS answers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            activity_session_id INTEGER NOT NULL REFERENCES activity_sessions(id) ON DELETE CASCADE,
            question_id TEXT NOT NULL,
            attempt_no INTEGER NOT NULL DEFAULT 1,
            selected_answer TEXT NOT NULL,
            is_correct INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(activity_session_id, question_id, attempt_no)
        );
        CREATE INDEX IF NOT EXISTS idx_answers_session ON answers(activity_session_id);
        """)
        # Migrations for databases from earlier LECTOAI builds.
        migrations = {
            "children": {
                "student_code": "TEXT", "pin_hash": "TEXT",
                "preferences_json": "TEXT NOT NULL DEFAULT '{}'",
                "consent_confirmed": "INTEGER NOT NULL DEFAULT 0",
            },
            "sessions": {"role": "TEXT NOT NULL DEFAULT 'parent'"},
            "activity_sessions": {
                "level": "TEXT NOT NULL DEFAULT 'basic'",
                "hints_used": "INTEGER NOT NULL DEFAULT 0",
                "retry_count": "INTEGER NOT NULL DEFAULT 0",
            },
        }
        for table, columns in migrations.items():
            existing = {row["name"] for row in con.execute(f"PRAGMA table_info({table})").fetchall()}
            for column, definition in columns.items():
                if column not in existing:
                    con.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        # Preserve internal legacy student identifiers for old database compatibility; children now enter by name.
        missing = con.execute("SELECT id FROM children WHERE student_code IS NULL OR student_code='' ").fetchall()
        for row in missing:
            con.execute("UPDATE children SET student_code=? WHERE id=?", (make_student_code(con), row["id"]))
        con.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_children_student_code ON children(student_code)")
        answer_columns = {row["name"] for row in con.execute("PRAGMA table_info(answers)").fetchall()}
        if "attempt_no" not in answer_columns:
            con.execute("DROP INDEX IF EXISTS idx_answers_session")
            con.execute("ALTER TABLE answers RENAME TO answers_legacy")
            con.executescript("""
                CREATE TABLE answers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    activity_session_id INTEGER NOT NULL REFERENCES activity_sessions(id) ON DELETE CASCADE,
                    question_id TEXT NOT NULL,
                    attempt_no INTEGER NOT NULL DEFAULT 1,
                    selected_answer TEXT NOT NULL,
                    is_correct INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(activity_session_id, question_id, attempt_no)
                );
                INSERT INTO answers(id,activity_session_id,question_id,attempt_no,selected_answer,is_correct,created_at)
                SELECT id,activity_session_id,question_id,1,selected_answer,is_correct,created_at FROM answers_legacy;
                DROP TABLE answers_legacy;
                CREATE INDEX IF NOT EXISTS idx_answers_session ON answers(activity_session_id);
            """)

        notices.init(con)


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str | None) -> bool:
    try:
        scheme, rounds, salt_hex, digest_hex = encoded.split("$")
        if scheme != "pbkdf2_sha256": return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(rounds)).hex()
        return hmac.compare_digest(actual, digest_hex)
    except (ValueError, TypeError, AttributeError):
        return False


def normalize_answer(value: str) -> str:
    value = unicodedata.normalize("NFKD", str(value)).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^A-Z0-9]", "", value.upper())


def json_response(start_response, status: int, payload: Any, headers: list[tuple[str, str]] | None = None):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    base = [("Content-Type", "application/json; charset=utf-8"), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "strict-origin-when-cross-origin")]
    if headers: base.extend(headers)
    start_response(f"{status} {HTTPStatus(status).phrase}", base)
    return [body]


def binary_response(start_response, status: int, body: bytes, content_type: str, filename: str):
    headers = [("Content-Type", content_type), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"), ("Content-Disposition", f'attachment; filename="{filename}"'), ("X-Content-Type-Options", "nosniff")]
    start_response(f"{status} {HTTPStatus(status).phrase}", headers)
    return [body]


def error(start_response, status: int, message: str, code: str = "error"):
    return json_response(start_response, status, {"error": {"code": code, "message": message}})


def parse_json(environ) -> dict[str, Any]:
    try: length = int(environ.get("CONTENT_LENGTH") or 0)
    except ValueError: raise ValueError("Longitud de solicitud inválida.")
    if length > MAX_BODY: raise OverflowError("La solicitud es demasiado grande.")
    raw = environ["wsgi.input"].read(length) if length else b"{}"
    try: data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError): raise ValueError("El cuerpo debe ser JSON válido.")
    if not isinstance(data, dict): raise ValueError("El cuerpo debe ser un objeto JSON.")
    return data


def cookies_from(environ) -> SimpleCookie:
    cookie = SimpleCookie(); cookie.load(environ.get("HTTP_COOKIE", "")); return cookie


def set_cookie(name: str, value: str, max_age: int, http_only: bool = True) -> tuple[str, str]:
    bits = [f"{name}={value}", "Path=/", "SameSite=Lax", f"Max-Age={max_age}"]
    if http_only: bits.append("HttpOnly")
    if COOKIE_SECURE: bits.append("Secure")
    return ("Set-Cookie", "; ".join(bits))


def clear_cookie(name: str, http_only: bool = True) -> tuple[str, str]:
    bits = [f"{name}=", "Path=/", "SameSite=Lax", "Max-Age=0"]
    if http_only: bits.append("HttpOnly")
    if COOKIE_SECURE: bits.append("Secure")
    return ("Set-Cookie", "; ".join(bits))


def session_for(environ):
    cookies = cookies_from(environ); morsel = cookies.get("lectoai_session")
    if not morsel: return None
    token_hash = hashlib.sha256(morsel.value.encode()).hexdigest()
    with db() as con:
        row = con.execute("""SELECT s.*, u.id AS uid, u.guardian_name, u.email
            FROM sessions s JOIN users u ON u.id=s.user_id
            WHERE s.token_hash=? AND s.expires_at>?""", (token_hash, int(time.time()))).fetchone()
    return dict(row) if row else None


def csrf_ok(environ, session=None) -> bool:
    supplied = environ.get("HTTP_X_CSRF_TOKEN", ""); cookie = cookies_from(environ).get("lectoai_csrf")
    if not supplied or not cookie or not hmac.compare_digest(supplied, cookie.value): return False
    if session and not hmac.compare_digest(supplied, session["csrf_token"]): return False
    origin = environ.get("HTTP_ORIGIN")
    if origin:
        host = environ.get("HTTP_HOST", "")
        scheme = "https" if environ.get("wsgi.url_scheme") == "https" else "http"
        if origin.rstrip("/") != f"{scheme}://{host}".rstrip("/"): return False
    return True


def create_session(user_id: int, role: str = "parent", active_child_id: int | None = None):
    raw = secrets.token_urlsafe(40); token_hash = hashlib.sha256(raw.encode()).hexdigest()
    csrf = secrets.token_urlsafe(32); expires = int(time.time()) + SESSION_TTL
    with db() as con:
        con.execute("DELETE FROM sessions WHERE expires_at<=?", (int(time.time()),))
        con.execute("INSERT INTO sessions(token_hash,user_id,active_child_id,role,csrf_token,expires_at,created_at) VALUES(?,?,?,?,?,?,?)",
                    (token_hash, user_id, active_child_id, role, csrf, expires, utc_now()))
    return raw, csrf


def login_is_limited(key: str) -> bool:
    now = time.time()
    with LOGIN_LOCK:
        attempts = [t for t in LOGIN_FAILURES.get(key, []) if now - t < 900]
        LOGIN_FAILURES[key] = attempts
        return len(attempts) >= 5


def record_login_failure(key: str) -> None:
    now = time.time()
    with LOGIN_LOCK:
        attempts = [t for t in LOGIN_FAILURES.get(key, []) if now - t < 900]
        attempts.append(now); LOGIN_FAILURES[key] = attempts


def clear_login_failures(key: str) -> None:
    with LOGIN_LOCK: LOGIN_FAILURES.pop(key, None)


def public_user(row) -> dict[str, Any]:
    return {"id": row["id"], "guardianName": row["guardian_name"], "email": row["email"]}


def list_children(parent_id: int):
    with db() as con:
        rows = con.execute("SELECT id,name,age,grade,created_at FROM children WHERE parent_id=? ORDER BY id", (parent_id,)).fetchall()
    return [{"id": r["id"], "name": r["name"], "age": r["age"], "grade": r["grade"], "createdAt": r["created_at"]} for r in rows]


def require_parent(session, start_response):
    if session["role"] != "parent":
        return None, error(start_response, 403, "Esta sección es privada para padres o tutores.", "parent_access_required")
    return True, None


def require_student_child(session, start_response):
    if session["role"] != "student":
        return None, error(start_response, 403, "Ingresa desde el acceso de estudiante para realizar actividades.", "student_access_required")
    child_id = session.get("active_child_id")
    if not child_id: return None, error(start_response, 401, "La sesión de estudiante no está activa.", "student_session_invalid")
    with db() as con:
        row = con.execute("SELECT id,parent_id,name,age,grade FROM children WHERE id=? AND parent_id=?", (child_id, session["user_id"])).fetchone()
    if not row: return None, error(start_response, 401, "No se encontró el perfil asociado a esta sesión.", "student_session_invalid")
    return dict(row), None


def require_active_parent_child(session):
    child_id = session.get("active_child_id")
    if not child_id: return None
    with db() as con:
        row = con.execute("SELECT id,parent_id,name,age,grade FROM children WHERE id=? AND parent_id=?", (child_id, session["user_id"])).fetchone()
    return dict(row) if row else None


def next_level_for_skill(child_id: int, skill_id: str) -> str:
    with db() as con:
        rows = con.execute("SELECT level,accuracy FROM activity_sessions WHERE child_id=? AND skill_id=? AND completed_at IS NOT NULL ORDER BY id DESC LIMIT 2", (child_id, skill_id)).fetchall()
    if not rows: return "basic"
    latest = rows[0]["level"]
    average = sum(r["accuracy"] for r in rows) / len(rows)
    order = ["basic", "intermediate", "advanced"]
    idx = order.index(latest) if latest in order else 0
    if len(rows) >= 2 and average >= 85 and idx < 2: return order[idx + 1]
    if rows[0]["accuracy"] < 50 and idx > 0: return order[idx - 1]
    return latest


def calculate_dashboard(child_id: int):
    with db() as con:
        sessions = con.execute("""SELECT id,skill_id,level,total_questions,correct_answers,accuracy,points_earned,stars_earned,hints_used,retry_count,started_at,completed_at
            FROM activity_sessions WHERE child_id=? AND completed_at IS NOT NULL ORDER BY id DESC""", (child_id,)).fetchall()
        grouped = con.execute("""SELECT skill_id, COUNT(*) AS sessions, SUM(total_questions) AS total,
            SUM(correct_answers) AS correct, SUM(hints_used) AS hints, SUM(retry_count) AS retries
            FROM activity_sessions WHERE child_id=? AND completed_at IS NOT NULL GROUP BY skill_id""", (child_id,)).fetchall()
        level_rows = con.execute("""SELECT skill_id, level, COUNT(*) AS sessions
            FROM activity_sessions WHERE child_id=? AND completed_at IS NOT NULL GROUP BY skill_id, level""", (child_id,)).fetchall()
    level_map = {skill["id"]: {"basic": 0, "intermediate": 0, "advanced": 0} for skill in SKILLS}
    for row in level_rows:
        if row["skill_id"] in level_map and row["level"] in level_map[row["skill_id"]]:
            level_map[row["skill_id"]][row["level"]] = int(row["sessions"])
    skill_map = {}
    for r in grouped:
        total = int(r["total"] or 0); correct = int(r["correct"] or 0)
        accuracy = round(correct / total * 100) if total else 0
        retries = int(r["retries"] or 0); hints = int(r["hints"] or 0)
        retry_rate = retries / total if total else 0
        hint_rate = hints / total if total else 0
        # A descriptive support index: lower accuracy and more support requests increase priority.
        support_index = max(0, round(accuracy - min(18, retry_rate * 12) - min(12, hint_rate * 8)))
        skill_map[r["skill_id"]] = {"sessions": int(r["sessions"]), "total": total, "correct": correct,
            "accuracy": accuracy, "hints": hints, "retries": retries, "supportIndex": support_index}
    skills = []
    for skill in SKILLS:
        item = skill_map.get(skill["id"], {"sessions": 0, "total": 0, "correct": 0, "accuracy": 0, "hints": 0, "retries": 0, "supportIndex": 0})
        skills.append({**skill, **item, "nextLevel": next_level_for_skill(child_id, skill["id"]),
                       "levelSessions": level_map.get(skill["id"], {"basic": 0, "intermediate": 0, "advanced": 0})})
    total_answers = sum(s["total"] for s in skills); total_correct = sum(s["correct"] for s in skills)
    overall = round(total_correct / total_answers * 100) if total_answers else 0
    played = [s for s in skills if s["total"] > 0]
    if played:
        rec = min(played, key=lambda s: (s["supportIndex"], s["accuracy"], -s["retries"], s["id"]))
        reasons = [f"El resultado registrado en {rec['name']} es {rec['accuracy']}% de aciertos."]
        if rec["retries"]: reasons.append(f"Se registraron {rec['retries']} reintentos.")
        if rec["hints"]: reasons.append(f"Se solicitaron {rec['hints']} pistas.")
        reasons.append("Se propone practicar esta habilidad con actividades guiadas; no es una evaluación diagnóstica.")
        rec_reason = " ".join(reasons)
    else:
        rec = skills[0]
        rec_reason = "Aún no hay sesiones completadas. Se propone comenzar con actividades básicas y observar el desempeño registrado."
    points = sum(r["points_earned"] for r in sessions); stars = sum(r["stars_earned"] for r in sessions)
    badges = []
    if sessions: badges.append("first")
    if len(sessions) >= 3: badges.append("steady")
    if any(r["accuracy"] == 100 for r in sessions): badges.append("perfect")
    if stars >= 20: badges.append("stars")
    if any(r["skill_id"] == "reading" for r in sessions): badges.append("reader")
    if any(r["skill_id"] == "writing" for r in sessions): badges.append("writer")
    history = []
    for r in sessions[:12]:
        skill = next((s for s in SKILLS if s["id"] == r["skill_id"]), None)
        date = r["completed_at"] or r["started_at"]
        try: date_label = datetime.fromisoformat(date).astimezone().strftime("%d/%m/%Y")
        except Exception: date_label = date[:10]
        history.append({"id": r["id"], "skillId": r["skill_id"], "skillName": skill["name"] if skill else r["skill_id"],
            "emoji": skill["emoji"] if skill else "📘", "level": r["level"], "levelLabel": LEVELS.get(r["level"], "Básico"),
            "correct": r["correct_answers"], "total": r["total_questions"], "accuracy": r["accuracy"],
            "hints": r["hints_used"], "retries": r["retry_count"], "points": r["points_earned"], "date": date_label})
    return {"skills": skills, "overallAccuracy": overall, "sessions": len(sessions), "points": points, "stars": stars,
        "badges": badges, "history": history,
        "recommendation": {"skillId": rec["id"], "name": rec["name"], "emoji": rec["emoji"], "accuracy": rec["accuracy"],
            "level": rec["nextLevel"], "levelLabel": LEVELS[rec["nextLevel"]], "reason": rec_reason}}


def pdf_escape(value: str) -> str:
    value = str(value).replace("\n", " ")
    value = value.encode("cp1252", "replace").decode("cp1252")
    return value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_report_pdf(child: dict[str, Any], dashboard: dict[str, Any]) -> bytes:
    lines = [
        f"Estudiante: {child['name']} | Edad: {child['age']} | Curso: {child['grade']}",
        f"Fecha de emision: {datetime.now().strftime('%d/%m/%Y %H:%M')}",
        "",
        f"RESUMEN: {dashboard['sessions']} sesiones | {dashboard['overallAccuracy']}% de aciertos | {dashboard['points']} puntos | {dashboard['stars']} estrellas",
        "",
        "RESULTADOS POR HABILIDAD",
    ]
    for s in dashboard["skills"]:
        lines.append(f"- {s['name']}: {s['accuracy']}% ({s['correct']}/{s['total']} respuestas), {s['sessions']} sesiones, {s['hints']} pistas, {s['retries']} reintentos")
    rec = dashboard["recommendation"]
    lines += ["", "RECOMENDACION DE PRACTICA", f"- Area: {rec['name']} | Nivel sugerido: {rec['levelLabel']}", f"- Motivo: {rec['reason']}", "", "ACTIVIDADES RECIENTES"]
    for h in dashboard["history"][:8]:
        lines.append(f"- {h['date']} | {h['skillName']} ({h['levelLabel']}): {h['correct']}/{h['total']} correctas ({h['accuracy']}%), pistas: {h['hints']}, reintentos: {h['retries']}")
    lines += ["", "NOTA IMPORTANTE", "Este reporte resume las respuestas registradas en LECTOAI. No es una evaluacion clinica ni diagnostica dislexia.", "LECTOAI es un recurso de apoyo educativo complementario y no sustituye la orientacion de profesionales especializados."]
    wrapped = []
    for line in lines:
        if len(line) <= 92: wrapped.append(line)
        else:
            words = line.split(); current = ""
            for word in words:
                if current and len(current) + len(word) + 1 > 92:
                    wrapped.append(current); current = word
                else: current = (current + " " + word).strip()
            if current: wrapped.append(current)
    # One-page report, with conservative line spacing for the MVP.
    commands = ["BT", "/F2 20 Tf", "48 752 Td", f"({pdf_escape('LECTOAI - Reporte de seguimiento')}) Tj", "/F1 10 Tf", "0 -28 Td"]
    for idx, line in enumerate(wrapped[:48]):
        if idx in (0, 4, 6, 6 + len(dashboard["skills"]) + 2, 6 + len(dashboard["skills"]) + 3 + len(dashboard["history"])):
            commands.append("/F2 10 Tf")
        else:
            commands.append("/F1 9 Tf")
        commands.append(f"({pdf_escape(line)}) Tj")
        commands.append("0 -14 Td")
    commands.append("ET")
    stream = ("\n".join(commands)).encode("cp1252", "replace")
    objects = []
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> /Contents 6 0 R >>")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
    objects.append(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
    pdf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"); offsets = [0]
    for i, obj in enumerate(objects, 1):
        offsets.append(len(pdf)); pdf.extend(f"{i} 0 obj\n".encode()); pdf.extend(obj); pdf.extend(b"\nendobj\n")
    xref = len(pdf); pdf.extend(f"xref\n0 {len(offsets)}\n".encode()); pdf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]: pdf.extend(f"{off:010d} 00000 n \n".encode())
    pdf.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode())
    return bytes(pdf)


def public_question(q: dict[str, Any]) -> dict[str, Any]:
    return {k: q[k] for k in ("id", "type", "emoji", "prompt", "options", "tokens", "pairs", "readText", "readChunks") if k in q}


def app(environ, start_response):
    path = unquote(environ.get("PATH_INFO", "/")); method = environ.get("REQUEST_METHOD", "GET").upper()
    if path.startswith("/api/"):
        if path == "/api/health" and method == "GET":
            return json_response(start_response, 200, {"ok": True, "service": "lectoai-4.1", "time": utc_now()})
        if path == "/api/csrf" and method == "GET":
            current = session_for(environ); token = current["csrf_token"] if current else secrets.token_urlsafe(32)
            return json_response(start_response, 200, {"csrfToken": token}, [set_cookie("lectoai_csrf", token, SESSION_TTL, http_only=False)])
        if path == "/api/activities" and method == "GET":
            return json_response(start_response, 200, {"skills": SKILLS, "levels": LEVELS, "questionsPerActivity": 5, "gameTypes": ["choice", "order", "text", "match"]})
        session = session_for(environ)
        if method not in ("GET", "HEAD") and not csrf_ok(environ, session):
            return error(start_response, 403, "La solicitud no superó la validación de seguridad. Actualiza la página e inténtalo de nuevo.", "csrf_failed")
        try: data = parse_json(environ) if method in ("POST", "PUT", "PATCH", "DELETE") else {}
        except OverflowError as exc: return error(start_response, 413, str(exc), "payload_too_large")
        except ValueError as exc: return error(start_response, 400, str(exc), "invalid_json")

        # Parent account creation and login.
        if path == "/api/auth/register" and method == "POST":
            guardian = str(data.get("guardianName", "")).strip(); email = str(data.get("email", "")).strip().lower(); password = str(data.get("password", ""))
            if not 2 <= len(guardian) <= 60: return error(start_response, 400, "El nombre del adulto debe tener entre 2 y 60 caracteres.", "validation_error")
            if len(email) > 254 or not EMAIL_RE.match(email): return error(start_response, 400, "Ingresa un correo electrónico válido.", "validation_error")
            if len(password) < 10 or len(password) > 128: return error(start_response, 400, "La contraseña debe tener entre 10 y 128 caracteres.", "validation_error")
            try:
                with db() as con:
                    cur = con.execute("INSERT INTO users(guardian_name,email,password_hash,created_at) VALUES(?,?,?,?)", (guardian,email,hash_password(password),utc_now()))
                    user = con.execute("SELECT id,guardian_name,email FROM users WHERE id=?", (cur.lastrowid,)).fetchone()
            except sqlite3.IntegrityError: return error(start_response, 409, "Ya existe una cuenta con ese correo.", "email_exists")
            raw, csrf = create_session(user["id"], "parent")
            return json_response(start_response, 201, {"user": public_user(user), "children": [], "role": "parent", "csrfToken": csrf}, [set_cookie("lectoai_session", raw, SESSION_TTL), set_cookie("lectoai_csrf", csrf, SESSION_TTL, http_only=False)])

        if path == "/api/auth/login" and method == "POST":
            email = str(data.get("email", "")).strip().lower(); password = str(data.get("password", "")); remote = environ.get("REMOTE_ADDR", "unknown")
            key = f"parent:{remote}:{email[:254]}"
            if login_is_limited(key): return error(start_response, 429, "Demasiados intentos. Espera 15 minutos.", "login_rate_limited")
            with db() as con: user = con.execute("SELECT id,guardian_name,email,password_hash FROM users WHERE email=? COLLATE NOCASE", (email,)).fetchone()
            if not user or not verify_password(password, user["password_hash"]):
                record_login_failure(key); return error(start_response, 401, "Correo o contraseña incorrectos.", "invalid_credentials")
            clear_login_failures(key); raw, csrf = create_session(user["id"], "parent")
            return json_response(start_response, 200, {"user": public_user(user), "children": list_children(user["id"]), "role": "parent", "csrfToken": csrf}, [set_cookie("lectoai_session", raw, SESSION_TTL), set_cookie("lectoai_csrf", csrf, SESSION_TTL, http_only=False)])

        # Child-friendly access: the student enters only the name registered by the adult.
        # This is suitable for the local academic MVP; public deployment needs a safer
        # classroom/family selection flow to prevent one child impersonating another.
        if path == "/api/student/login" and method == "POST":
            name = " ".join(str(data.get("name", "")).strip().split())
            normalized = normalize_student_name(name)
            remote = environ.get("REMOTE_ADDR", "unknown")
            key = f"student-name:{remote}:{normalized[:60]}"
            if not 2 <= len(name) <= 40:
                return error(start_response, 400, "Escribe tu nombre para entrar.", "validation_error")
            if login_is_limited(key):
                return error(start_response, 429, "Espera un momento y vuelve a intentarlo con ayuda de tu familia.", "login_rate_limited")
            with db() as con:
                all_children = con.execute(
                    "SELECT id,parent_id,name,age,grade FROM children"
                ).fetchall()
            matches = [row for row in all_children if normalize_student_name(row["name"]) == normalized]
            if len(matches) != 1:
                record_login_failure(key)
                if len(matches) > 1:
                    return error(
                        start_response, 409,
                        "Hay más de un perfil con ese nombre. Pide a tu familiar que añada tu apellido o un apodo para diferenciarlo.",
                        "student_name_ambiguous"
                    )
                return error(
                    start_response, 401,
                    "No encontramos ese nombre. Revisa cómo lo escribió tu familiar o pide ayuda.",
                    "invalid_student_name"
                )
            child = matches[0]
            clear_login_failures(key)
            raw, csrf = create_session(child["parent_id"], "student", child["id"])
            student = {"id": child["id"], "name": child["name"], "age": child["age"], "grade": child["grade"]}
            return json_response(
                start_response, 200,
                {"role": "student", "child": student, "csrfToken": csrf},
                [set_cookie("lectoai_session", raw, SESSION_TTL), set_cookie("lectoai_csrf", csrf, SESSION_TTL, http_only=False)]
            )

        if path == "/api/auth/logout" and method == "POST":
            if session:
                with db() as con: con.execute("DELETE FROM sessions WHERE token_hash=?", (session["token_hash"],))
            return json_response(start_response, 200, {"ok": True}, [clear_cookie("lectoai_session"), clear_cookie("lectoai_csrf", http_only=False)])

        if path == "/api/me" and method == "GET":
            if not session: return json_response(start_response, 200, {"authenticated": False})
            if session["role"] == "student":
                child, failure = require_student_child(session, start_response)
                if failure: return failure
                return json_response(start_response, 200, {"authenticated": True, "role": "student", "child": {k: child[k] for k in ("id", "name", "age", "grade")}, "csrfToken": session["csrf_token"]})
            user = {"id": session["uid"], "guardianName": session["guardian_name"], "email": session["email"]}
            return json_response(start_response, 200, {"authenticated": True, "role": "parent", "user": user, "children": list_children(session["user_id"]), "activeChildId": session["active_child_id"], "csrfToken": session["csrf_token"]})

        if not session: return error(start_response, 401, "Inicia sesión para continuar.", "authentication_required")

        if path.startswith("/api/notifications"):
            _, failure = require_parent(session, start_response)
            if failure: return failure
            parent_id = session["user_id"]
            if path == "/api/notifications" and method == "GET":
                notices.scan(db, SKILLS, parent_id)
                return json_response(start_response, 200, notices.inbox(db, parent_id))
            m = re.fullmatch(r"/api/notifications/preferences/(\d+)", path)
            if m and method == "POST":
                try: saved = notices.save(db, parent_id, int(m.group(1)), data)
                except ValueError as exc: return error(start_response, 400, str(exc), "validation_error")
                if not saved: return error(start_response, 404, "No se encontró ese perfil en tu cuenta.", "child_not_found")
                return json_response(start_response, 200, {"ok": True})
            m = re.fullmatch(r"/api/notifications/(\d+)/read", path)
            if method == "POST" and (m or path == "/api/notifications/read-all"):
                count = notices.mark(db, parent_id, int(m.group(1)) if m else None)
                if m and not count: return error(start_response, 404, "Aviso no encontrado.", "not_found")
                return json_response(start_response, 200, {"ok": True})
            return error(start_response, 404, "Ruta no encontrada.", "not_found")

        if path == "/api/children" and method == "GET":
            _, failure = require_parent(session, start_response)
            if failure: return failure
            return json_response(start_response, 200, {"children": list_children(session["user_id"])})

        if path == "/api/children" and method == "POST":
            _, failure = require_parent(session, start_response)
            if failure: return failure
            name = str(data.get("name", "")).strip()
            try: age = int(data.get("age"))
            except (ValueError, TypeError): return error(start_response, 400, "Selecciona una edad válida.", "validation_error")
            grade = str(data.get("grade", ""))
            if not 2 <= len(name) <= 40: return error(start_response, 400, "El nombre del estudiante debe tener entre 2 y 40 caracteres.", "validation_error")
            if not 6 <= age <= 12 or grade not in GRADE_OPTIONS: return error(start_response, 400, "La edad o el curso no son válidos.", "validation_error")
            if data.get("guardianConsent") is not True: return error(start_response, 400, "Confirma que eres el adulto responsable y autorizas la creación del perfil.", "consent_required")
            normalized_name = normalize_student_name(name)
            # The student signs in using only their name, so names must be unique
            # across this MVP. A process lock prevents two simultaneous registrations
            # from passing the same check in this local single-server deployment.
            with CHILD_NAME_LOCK:
                with db() as con:
                    existing_names = con.execute("SELECT name FROM children").fetchall()
                    if any(normalize_student_name(row["name"]) == normalized_name for row in existing_names):
                        return error(
                            start_response, 409,
                            "Ese nombre ya está registrado. Añade un apellido o un apodo diferente para identificar al estudiante.",
                            "duplicate_student_name"
                        )
                    # student_code and pin_hash remain only for compatibility with older databases.
                    code = make_student_code(con)
                    cur = con.execute(
                        "INSERT INTO children(parent_id,name,age,grade,student_code,pin_hash,consent_confirmed,created_at) VALUES(?,?,?,?,?,NULL,1,?)",
                        (session["user_id"],name,age,grade,code,utc_now())
                    )
                    child = con.execute("SELECT id,name,age,grade,created_at FROM children WHERE id=?", (cur.lastrowid,)).fetchone()
            public_child = {"id": child["id"], "name": child["name"], "age": child["age"], "grade": child["grade"], "createdAt": child["created_at"]}
            return json_response(start_response, 201, {"child": public_child, "children": list_children(session["user_id"])})


        child_management_match = re.fullmatch(r"/api/children/(\d+)/(update|delete)", path)
        if child_management_match and method == "POST":
            _, failure = require_parent(session, start_response)
            if failure: return failure
            child_id = int(child_management_match.group(1))
            action = child_management_match.group(2)

            if action == "update":
                name = " ".join(str(data.get("name", "")).strip().split())
                try: age = int(data.get("age"))
                except (ValueError, TypeError): return error(start_response, 400, "Selecciona una edad válida.", "validation_error")
                grade = str(data.get("grade", ""))
                if not 2 <= len(name) <= 40: return error(start_response, 400, "El nombre del estudiante debe tener entre 2 y 40 caracteres.", "validation_error")
                if not 6 <= age <= 12 or grade not in GRADE_OPTIONS: return error(start_response, 400, "La edad o el curso no son válidos.", "validation_error")
                normalized_name = normalize_student_name(name)
                with CHILD_NAME_LOCK:
                    with db() as con:
                        owned = con.execute(
                            "SELECT id FROM children WHERE id=? AND parent_id=?",
                            (child_id, session["user_id"])
                        ).fetchone()
                        if not owned:
                            return error(start_response, 404, "No se encontró ese perfil en tu cuenta.", "child_not_found")
                        other_names = con.execute(
                            "SELECT id,name FROM children WHERE id<>?",
                            (child_id,)
                        ).fetchall()
                        if any(normalize_student_name(row["name"]) == normalized_name for row in other_names):
                            return error(
                                start_response, 409,
                                "Ese nombre ya está registrado. Prueba con un apellido o un apodo diferente.",
                                "duplicate_student_name"
                            )
                        con.execute(
                            "UPDATE children SET name=?,age=?,grade=? WHERE id=? AND parent_id=?",
                            (name, age, grade, child_id, session["user_id"])
                        )
                        child = con.execute(
                            "SELECT id,name,age,grade,created_at FROM children WHERE id=?",
                            (child_id,)
                        ).fetchone()
                public_child = {
                    "id": child["id"], "name": child["name"], "age": child["age"],
                    "grade": child["grade"], "createdAt": child["created_at"]
                }
                return json_response(
                    start_response, 200,
                    {"child": public_child, "children": list_children(session["user_id"])}
                )

            # Deleting a profile also removes its activity history through the
            # database's ON DELETE CASCADE rules and invalidates its student sessions.
            with db() as con:
                owned = con.execute(
                    "SELECT id FROM children WHERE id=? AND parent_id=?",
                    (child_id, session["user_id"])
                ).fetchone()
                if not owned:
                    return error(start_response, 404, "No se encontró ese perfil en tu cuenta.", "child_not_found")
                con.execute(
                    "DELETE FROM sessions WHERE role='student' AND active_child_id=?",
                    (child_id,)
                )
                con.execute(
                    "DELETE FROM children WHERE id=? AND parent_id=?",
                    (child_id, session["user_id"])
                )
            remaining = list_children(session["user_id"])
            return json_response(
                start_response, 200,
                {"ok": True, "deletedChildId": child_id, "children": remaining}
            )

        if path == "/api/children/select" and method == "POST":
            _, failure = require_parent(session, start_response)
            if failure: return failure
            try: child_id = int(data.get("childId"))
            except (TypeError, ValueError): return error(start_response, 400, "Selecciona un estudiante válido.", "validation_error")
            with db() as con:
                child = con.execute("SELECT id,name,age,grade FROM children WHERE id=? AND parent_id=?", (child_id, session["user_id"])).fetchone()
                if not child: return error(start_response, 404, "No se encontró ese perfil de estudiante.", "child_not_found")
                con.execute("UPDATE sessions SET active_child_id=? WHERE token_hash=?", (child_id, session["token_hash"]))
            return json_response(start_response, 200, {"activeChild": dict(child)})

        if path == "/api/children/clear" and method == "POST":
            _, failure = require_parent(session, start_response)
            if failure: return failure
            with db() as con: con.execute("UPDATE sessions SET active_child_id=NULL WHERE token_hash=?", (session["token_hash"],))
            return json_response(start_response, 200, {"ok": True})

        if path == "/api/dashboard" and method == "GET":
            _, failure = require_parent(session, start_response)
            if failure: return failure
            child = require_active_parent_child(session)
            if not child: return error(start_response, 409, "Selecciona un perfil de estudiante para consultar su progreso.", "active_child_required")
            return json_response(start_response, 200, {"child": {k: child[k] for k in ("id", "name", "age", "grade")}, **calculate_dashboard(child["id"])})

        if path == "/api/reports/pdf" and method == "GET":
            _, failure = require_parent(session, start_response)
            if failure: return failure
            child = require_active_parent_child(session)
            if not child: return error(start_response, 409, "Selecciona un estudiante para generar el reporte.", "active_child_required")
            dashboard = calculate_dashboard(child["id"])
            pdf = build_report_pdf(child, dashboard)
            safe_name = re.sub(r"[^a-zA-Z0-9_-]+", "_", child["name"]).strip("_") or "estudiante"
            return binary_response(start_response, 200, pdf, "application/pdf", f"reporte_lectoai_{safe_name}.pdf")

        if path == "/api/student/dashboard" and method == "GET":
            child, failure = require_student_child(session, start_response)
            if failure: return failure
            dashboard = calculate_dashboard(child["id"])
            return json_response(start_response, 200, {"child": {k: child[k] for k in ("id", "name", "age", "grade")}, **dashboard})

        if path.startswith("/api/activities/") and path.endswith("/start") and method == "POST":
            child, failure = require_student_child(session, start_response)
            if failure: return failure
            skill_id = path.split("/")[3]
            skill_bank = QUESTION_BANK.get(skill_id)
            if not skill_bank: return error(start_response, 404, "No se encontró esa actividad.", "activity_not_found")
            level = str(data.get("level", "basic"))
            if level not in LEVELS: return error(start_response, 400, "Selecciona un nivel válido.", "validation_error")
            prerequisites = {"intermediate": "basic", "advanced": "intermediate"}
            required_level = prerequisites.get(level)
            if required_level:
                with db() as con:
                    completed_prerequisite = con.execute(
                        "SELECT COUNT(*) AS total FROM activity_sessions WHERE child_id=? AND skill_id=? AND level=? AND completed_at IS NOT NULL",
                        (child["id"], skill_id, required_level)
                    ).fetchone()["total"]
                if not completed_prerequisite:
                    with db() as con:
                        already_practiced_this_or_later = con.execute(
                            "SELECT COUNT(*) AS total FROM activity_sessions WHERE child_id=? AND skill_id=? AND level IN (?,?) AND completed_at IS NOT NULL",
                            (child["id"], skill_id, level, "advanced" if level == "intermediate" else "advanced")
                        ).fetchone()["total"]
                    if already_practiced_this_or_later:
                        completed_prerequisite = 1
                if not completed_prerequisite:
                    label = LEVELS[required_level].lower()
                    return error(
                        start_response, 403,
                        f"Primero completa una aventura de nivel {label} para abrir este nivel. Puedes practicar a tu ritmo.",
                        "level_locked"
                    )
            questions = skill_bank[level]
            with db() as con:
                cur = con.execute("INSERT INTO activity_sessions(child_id,skill_id,level,total_questions,started_at) VALUES(?,?,?,?,?)", (child["id"],skill_id,level,len(questions),utc_now()))
                activity_id = cur.lastrowid
            return json_response(start_response, 201, {"activitySessionId": activity_id, "skill": next(s for s in SKILLS if s["id"] == skill_id), "level": level, "levelLabel": LEVELS[level], "questions": [public_question(q) for q in questions]})

        if path.startswith("/api/activity-sessions/") and path.endswith("/hint") and method == "POST":
            child, failure = require_student_child(session, start_response)
            if failure: return failure
            parts = path.strip("/").split("/")
            try: activity_id = int(parts[2])
            except (IndexError, ValueError): return error(start_response, 404, "Sesión de actividad no válida.", "activity_not_found")
            question_id = str(data.get("questionId", ""))
            with db() as con:
                activity = con.execute("SELECT * FROM activity_sessions WHERE id=? AND child_id=? AND completed_at IS NULL", (activity_id, child["id"])).fetchone()
                question = next((q for q in QUESTION_BANK.get(activity["skill_id"], {}).get(activity["level"], []) if q["id"] == question_id), None) if activity else None
                if not question: return error(start_response, 404, "No se encontró la pregunta de esta actividad.", "question_not_found")
                con.execute("UPDATE activity_sessions SET hints_used=hints_used+1 WHERE id=?", (activity_id,))
            return json_response(start_response, 200, {"hint": question["hint"]})

        if path.startswith("/api/activity-sessions/") and path.endswith("/answer") and method == "POST":
            child, failure = require_student_child(session, start_response)
            if failure: return failure
            parts = path.strip("/").split("/")
            try: activity_id = int(parts[2])
            except (IndexError, ValueError): return error(start_response, 404, "Sesión de actividad no válida.", "activity_not_found")
            question_id = str(data.get("questionId", "")); answer = str(data.get("answer", "")).strip()
            if not answer or len(answer) > 500: return error(start_response, 400, "Escribe o selecciona una respuesta válida.", "invalid_answer")
            with db() as con:
                activity = con.execute("SELECT * FROM activity_sessions WHERE id=? AND child_id=?", (activity_id, child["id"])).fetchone()
                if not activity or activity["completed_at"]: return error(start_response, 404, "La sesión no está disponible.", "activity_not_found")
                question = next((q for q in QUESTION_BANK.get(activity["skill_id"], {}).get(activity["level"], []) if q["id"] == question_id), None)
                if not question: return error(start_response, 404, "No se encontró la pregunta.", "question_not_found")
                if question["type"] == "choice" and answer not in question["options"]: return error(start_response, 400, "Selecciona una de las opciones disponibles.", "invalid_answer")
                previous = con.execute("SELECT COUNT(*) AS attempts, MAX(is_correct) AS solved FROM answers WHERE activity_session_id=? AND question_id=?", (activity_id, question_id)).fetchone()
                if previous["solved"]: return error(start_response, 409, "Esta pregunta ya fue resuelta correctamente.", "question_already_solved")
                if previous["attempts"] >= 3: return error(start_response, 409, "Ya utilizaste los tres intentos disponibles.", "attempts_exhausted")
                attempt_no = int(previous["attempts"]) + 1
                correct = normalize_answer(answer) == normalize_answer(question["answer"])
                con.execute("INSERT INTO answers(activity_session_id,question_id,attempt_no,selected_answer,is_correct,created_at) VALUES(?,?,?,?,?,?)", (activity_id,question_id,attempt_no,answer,int(correct),utc_now()))
                if attempt_no > 1: con.execute("UPDATE activity_sessions SET retry_count=retry_count+1 WHERE id=?", (activity_id,))
            result = {"correct": correct, "hint": question["hint"], "attempt": attempt_no, "canRetry": (not correct and attempt_no < 3)}
            if correct: result["explanation"] = question["explain"]
            return json_response(start_response, 200, result)

        if path.startswith("/api/activity-sessions/") and path.endswith("/finish") and method == "POST":
            child, failure = require_student_child(session, start_response)
            if failure: return failure
            parts = path.strip("/").split("/")
            try: activity_id = int(parts[2])
            except (IndexError, ValueError): return error(start_response, 404, "Sesión de actividad no válida.", "activity_not_found")
            with db() as con:
                activity = con.execute("SELECT * FROM activity_sessions WHERE id=? AND child_id=?", (activity_id, child["id"])).fetchone()
                if not activity: return error(start_response, 404, "No se encontró la sesión.", "activity_not_found")
                if activity["completed_at"]: return error(start_response, 409, "Esta actividad ya fue finalizada.", "already_finished")
                row = con.execute("""SELECT COUNT(*) AS total, COALESCE(SUM(question_correct),0) AS correct FROM
                    (SELECT question_id, MAX(is_correct) AS question_correct FROM answers WHERE activity_session_id=? GROUP BY question_id) answered_questions""", (activity_id,)).fetchone()
                if row["total"] != activity["total_questions"]: return error(start_response, 409, "Responde todas las preguntas antes de finalizar.", "questions_pending")
                correct = int(row["correct"]); total = int(row["total"]); accuracy = round(correct / total * 100) if total else 0
                points = correct * 10 + 10; stars = max(1, correct); completed = utc_now()
                con.execute("UPDATE activity_sessions SET correct_answers=?,accuracy=?,points_earned=?,stars_earned=?,completed_at=? WHERE id=?", (correct,accuracy,points,stars,completed,activity_id))
            dash = calculate_dashboard(child["id"])
            return json_response(start_response, 200, {"correct": correct, "total": total, "accuracy": accuracy, "pointsEarned": points, "starsEarned": stars, "recommendation": dash["recommendation"]})

        if path == "/api/account" and method == "DELETE":
            _, failure = require_parent(session, start_response)
            if failure: return failure
            with db() as con: con.execute("DELETE FROM users WHERE id=?", (session["user_id"],))
            return json_response(start_response, 200, {"ok": True}, [clear_cookie("lectoai_session"), clear_cookie("lectoai_csrf", http_only=False)])
        return error(start_response, 404, "Ruta de API no encontrada.", "not_found")

    # This MVP serves only the public app shell. Never expose Python source, tests or the SQLite file.
    if path not in ("/", "/index.html"):
        return error(start_response, 404, "Archivo no encontrado.", "not_found")
    file_path = BASE_DIR / "index.html"
    if not file_path.is_file(): return error(start_response, 404, "Archivo no encontrado.", "not_found")
    content = file_path.read_bytes()
    suffix = file_path.suffix.lower()
    content_type = {".html":"text/html; charset=utf-8", ".css":"text/css; charset=utf-8", ".js":"application/javascript; charset=utf-8", ".png":"image/png", ".svg":"image/svg+xml", ".ico":"image/x-icon"}.get(suffix, "application/octet-stream")
    headers = [("Content-Type", content_type), ("Content-Length", str(len(content))),
        ("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0"), ("Pragma", "no-cache"), ("Expires", "0"),
        ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"), ("Referrer-Policy", "strict-origin-when-cross-origin"),
        ("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'")]
    start_response("200 OK", headers); return [content]


class ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True
    allow_reuse_address = True


def main() -> None:
    init_db()
    httpd = None
    last_error = None
    selected_port = PORT
    # If an older LECTOAI server is still using port 8000, start this version
    # on the next free local port instead of silently leaving the old page open.
    for candidate_port in range(PORT, PORT + 21):
        try:
            httpd = make_server(HOST, candidate_port, app, server_class=ThreadingWSGIServer, handler_class=WSGIRequestHandler)
            selected_port = candidate_port
            break
        except OSError as exc:
            last_error = exc
    if httpd is None:
        raise RuntimeError("No se encontró un puerto libre entre %s y %s." % (PORT, PORT + 20)) from last_error
    url = "http://%s:%s" % (HOST, selected_port)
    with httpd:
        if selected_port != PORT:
            print("El puerto %s ya estaba ocupado; LECTOAI 4.1 usará el puerto %s." % (PORT, selected_port))
        print("LECTOAI 4.1 está disponible en %s" % url)
        print("Base de datos: %s" % DB_PATH)
        try:
            webbrowser.open(url)
        except Exception:
            pass
        stop_notices = threading.Event()
        worker = threading.Thread(target=notices.worker, args=(db, SKILLS, stop_notices), daemon=True)
        worker.start()
        try: httpd.serve_forever()
        except KeyboardInterrupt: print("\nServidor detenido.")
        finally: stop_notices.set()


if __name__ == "__main__":
    main()
