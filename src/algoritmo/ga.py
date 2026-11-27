"""Núcleo del algoritmo genético (entrega de Oswaldo).

Cada posición representa UNA hora semanal de una materia y grupo, identificada
por clase_id. Sólo evolucionan profesor y slot: el cruce no pierde clases.
El fitness se maximiza y se puede sustituir por fitness(individuo) de Valeria.
La reparación es heurística: no demuestra factibilidad. Consultar violaciones
del resultado antes de utilizar o exportar el horario.

Demo: python -m src.algoritmo.ga datos_universidad.xlsx --semilla 42
"""

import argparse
import math
import random
from collections import Counter
from dataclasses import dataclass, replace
from typing import Callable, List, Optional, Sequence, Tuple

from ..core.config import get_all_slots
from ..core.modelos import Grupo, Materia, Profesor


@dataclass(frozen=True)
class Clase:
    grupo: str
    materia: str
    cuatrimestre: int
    hora_semanal: int


@dataclass(frozen=True)
class Gen:
    clase_id: int
    profesor: str
    slot_id: int


Individuo = Tuple[Gen, ...]


@dataclass(frozen=True)
class ResultadoGA:
    mejor: Individuo
    fitness: float
    historial: Tuple[float, ...]
    generaciones: int
    violaciones: int


class AlgoritmoGenetico:
    """Operadores independientes con RNG local reproducible.

    Se reutilizan las relaciones Materia.grupos_que_cursan del lector actual.
    Cada hora puede asignarse a un profesor distinto, como en el motor previo.
    El turno del grupo y la disponibilidad explícita definen los dominios.
    turno_preferido queda para el futuro fitness de preferencias; no se trata
    como indisponibilidad. horas_asignadas de los modelos no se modifica.
    """

    def __init__(self, grupos: Sequence[Grupo], materias: Sequence[Materia],
                 profesores: Sequence[Profesor], *, semilla: Optional[int] = None,
                 fitness: Optional[Callable[[Individuo], float]] = None):
        self.rng = random.Random(semilla)
        self.grupos = {g.nombre: g for g in grupos}
        self.profesores = {p.nombre: p for p in profesores}
        if len(self.grupos) != len(grupos) or len(self.profesores) != len(profesores):
            raise ValueError('Los nombres de grupos y profesores deben ser únicos')
        if any(not isinstance(p.horas_disponibles, int) or p.horas_disponibles < 0
               for p in profesores):
            raise ValueError('Las horas disponibles deben ser enteros no negativos')
        self.slots = tuple(s for turno in ('Matutino', 'Vespertino')
                           for s in get_all_slots(turno))
        self.clases: List[Clase] = []
        self.dominios = []
        relaciones = set()
        for materia in materias:
            if not isinstance(materia.horas_semana, int) or materia.horas_semana <= 0:
                raise ValueError('Las horas semanales deben ser enteros positivos')
            for grupo in materia.grupos_que_cursan:
                if grupo.nombre not in self.grupos or self.grupos[grupo.nombre] != grupo:
                    raise ValueError('Materia vinculada a un grupo desconocido o diferente')
                if grupo.cuatrimestre != materia.cuatrimestre:
                    raise ValueError('El cuatrimestre de grupo y materia no coincide')
                if grupo.turno not in ('Matutino', 'Vespertino'):
                    raise ValueError('Turno de grupo inválido')
                clave = (grupo.nombre, materia.cuatrimestre, materia.nombre)
                if clave in relaciones:
                    raise ValueError('Relación grupo-materia duplicada')
                relaciones.add(clave)
                candidatos = tuple(
                    (p.nombre, i) for p in profesores
                    if p.puede_impartir(materia.nombre) and p.horas_disponibles > 0
                    for i, s in enumerate(self.slots)
                    if s.turno == grupo.turno and self._disponible(p, s))
                if not candidatos:
                    raise ValueError(f'Sin profesor/slot disponible: {clave}')
                for hora in range(materia.horas_semana):
                    self.clases.append(Clase(grupo.nombre, materia.nombre,
                                             materia.cuatrimestre, hora))
                    self.dominios.append(candidatos)
        if not self.clases:
            raise ValueError('No hay clases requeridas; revisa grupos_que_cursan')
        self._dominios_set = [set(d) for d in self.dominios]
        self.fitness = fitness if fitness is not None else self.fitness_prueba

    @staticmethod
    def _disponible(profesor, slot):
        # Comparar minutos completos; el método previo del modelo trunca minutos.
        def minutos(hora):
            h, m = map(int, hora.split(':'))
            return 60 * h + m
        if not profesor.disponibilidad_horaria:
            return True
        return any(minutos(inicio) <= minutos(slot.hora_inicio)
                   and minutos(slot.hora_fin) <= minutos(fin)
                   for inicio, fin in profesor.disponibilidad_horaria.get(slot.dia, []))

    def _canonico(self, individuo):
        if (len(individuo) != len(self.clases)
                or any(g.clase_id != i for i, g in enumerate(individuo))):
            raise ValueError('Se requiere exactamente un gen por clase, en orden')

    def contar_violaciones(self, individuo: Individuo) -> int:
        """Comprobación mínima para reparación/fitness de prueba, sin pesos blandos."""
        self._canonico(individuo)
        grupos, docentes, cargas = Counter(), Counter(), Counter()
        errores = 0
        for gen in individuo:
            if (gen.profesor, gen.slot_id) not in self._dominios_set[gen.clase_id]:
                errores += 1
                continue
            clase, slot = self.clases[gen.clase_id], self.slots[gen.slot_id]
            tiempo = (slot.dia, slot.hora_inicio)
            grupos[(clase.grupo, tiempo)] += 1
            docentes[(gen.profesor, tiempo)] += 1
            cargas[gen.profesor] += 1
        errores += sum(n - 1 for n in grupos.values())
        errores += sum(n - 1 for n in docentes.values())
        errores += sum(max(0, n - self.profesores[p].horas_disponibles)
                       for p, n in cargas.items())
        return errores

    def fitness_prueba(self, individuo: Individuo) -> float:
        """Cero = sin infracciones básicas; valores negativos = infracciones."""
        return -float(self.contar_violaciones(individuo))

    def reparar(self, individuo: Sequence[Gen]) -> Individuo:
        """Reconstruye clases perdidas/duplicadas y reduce choques/cargas.

        Conserva primero asignaciones válidas de clases con menos alternativas.
        Si no hay hueco factible, elige el de menor conflicto y deja constancia
        mediante contar_violaciones; nunca descarta horas para aparentar éxito.
        """
        originales = {}
        for gen in individuo:
            if 0 <= gen.clase_id < len(self.clases):
                originales.setdefault(gen.clase_id, gen)
        orden = list(range(len(self.clases)))
        self.rng.shuffle(orden)
        orden.sort(key=lambda i: len(self.dominios[i]))
        grupos, docentes, cargas = Counter(), Counter(), Counter()
        reparado = [None] * len(self.clases)
        for i in orden:
            grupo = self.clases[i].grupo

            def coste(par):
                profesor, slot_id = par
                slot = self.slots[slot_id]
                tiempo = (slot.dia, slot.hora_inicio)
                return (grupos[(grupo, tiempo)] + docentes[(profesor, tiempo)]
                        + int(cargas[profesor] >= self.profesores[profesor].horas_disponibles))

            anterior = originales.get(i)
            par = (anterior.profesor, anterior.slot_id) if anterior else None
            if par not in self._dominios_set[i] or coste(par) != 0:
                opciones = list(self.dominios[i])
                self.rng.shuffle(opciones)
                par = min(opciones, key=coste)
            profesor, slot_id = par
            reparado[i] = Gen(i, profesor, slot_id)
            slot = self.slots[slot_id]
            tiempo = (slot.dia, slot.hora_inicio)
            grupos[(grupo, tiempo)] += 1
            docentes[(profesor, tiempo)] += 1
            cargas[profesor] += 1
        return tuple(reparado)

    def poblacion_inicial(self, cantidad: int, heuristica: bool = True) -> List[Individuo]:
        if cantidad < 1:
            raise ValueError('La población debe ser positiva')
        poblacion = []
        for _ in range(cantidad):
            individuo = tuple(Gen(i, *self.rng.choice(d)) for i, d in enumerate(self.dominios))
            poblacion.append(self.reparar(individuo) if heuristica else individuo)
        return poblacion

    def seleccionar(self, poblacion, puntuaciones, torneo=3) -> Individuo:
        """Torneo: admite fitness negativo y empates, sin normalizar ruletas."""
        if not poblacion or len(poblacion) != len(puntuaciones) or torneo < 1:
            raise ValueError('Población, puntuaciones o tamaño de torneo inválidos')
        candidatos = self.rng.sample(range(len(poblacion)), min(torneo, len(poblacion)))
        return poblacion[max(candidatos, key=lambda i: puntuaciones[i])]

    def cruzar(self, padre: Individuo, madre: Individuo):
        """Cruce uniforme por identidad de clase; no copia listas compartidas."""
        self._canonico(padre)
        self._canonico(madre)
        a, b = [], []
        for x, y in zip(padre, madre):
            if self.rng.random() < 0.5:
                x, y = y, x
            a.append(x)
            b.append(y)
        return tuple(a), tuple(b)

    def mutar(self, individuo: Individuo, modo: Optional[str] = None) -> Individuo:
        """Mueve una clase o intercambia slots; respeta dominios individuales."""
        self._canonico(individuo)
        modo = modo or self.rng.choice(('mover', 'intercambiar'))
        if modo not in ('mover', 'intercambiar'):
            raise ValueError('Modo de mutación desconocido')
        genes = list(individuo)
        if modo == 'mover':
            i = self.rng.randrange(len(genes))
            actual = (genes[i].profesor, genes[i].slot_id)
            opciones = [par for par in self.dominios[i] if par != actual]
            if opciones:
                genes[i] = Gen(i, *self.rng.choice(opciones))
        elif len(genes) > 1:
            i, j = self.rng.sample(range(len(genes)), 2)
            a, b = genes[i], genes[j]
            if ((a.profesor, b.slot_id) in self._dominios_set[i]
                    and (b.profesor, a.slot_id) in self._dominios_set[j]):
                genes[i] = replace(a, slot_id=b.slot_id)
                genes[j] = replace(b, slot_id=a.slot_id)
        return tuple(genes)

    def ejecutar(self, poblacion=40, generaciones=100, tasa_cruce=0.8,
                 tasa_mutacion=0.2, elitismo=2, torneo=3,
                 objetivo: Optional[float] = None) -> ResultadoGA:
        """Maximiza fitness; historial incluye generación inicial y cada iteración.

        objetivo=None ejecuta todas las generaciones. No presupone que un fitness
        externo alcance su óptimo en cero. El mejor global se conserva incluso
        cuando elitismo=0. La factibilidad se informa separada del fitness.
        """
        if (poblacion < 2 or generaciones < 0 or not 0 <= elitismo < poblacion
                or torneo < 1 or not 0 <= tasa_cruce <= 1 or not 0 <= tasa_mutacion <= 1):
            raise ValueError('Parámetros del AG inválidos')
        actual = self.poblacion_inicial(poblacion)
        mejor, valor = None, -math.inf
        historial = []
        for generacion in range(generaciones + 1):
            scores = [float(self.fitness(ind)) for ind in actual]
            if not all(math.isfinite(s) for s in scores):
                raise ValueError('El fitness debe ser numérico y finito')
            orden = sorted(range(poblacion), key=lambda i: scores[i], reverse=True)
            if mejor is None or scores[orden[0]] > valor:
                mejor, valor = actual[orden[0]], scores[orden[0]]
            historial.append(valor)
            if generacion == generaciones or (objetivo is not None and valor >= objetivo):
                break
            siguiente = [actual[i] for i in orden[:elitismo]]
            while len(siguiente) < poblacion:
                a = self.seleccionar(actual, scores, torneo)
                b = self.seleccionar(actual, scores, torneo)
                hijos = self.cruzar(a, b) if self.rng.random() < tasa_cruce else (a, b)
                for hijo in hijos:
                    if len(siguiente) == poblacion:
                        break
                    if self.rng.random() < tasa_mutacion:
                        hijo = self.mutar(hijo)
                    siguiente.append(self.reparar(hijo))
            actual = siguiente
        return ResultadoGA(mejor, valor, tuple(historial), generacion,
                           self.contar_violaciones(mejor))

    def a_horario(self, individuo: Individuo):
        """Convierte al formato existente sólo si no hay infracciones básicas."""
        if self.contar_violaciones(individuo):
            raise ValueError('No se puede convertir un individuo con violaciones')
        horario = {g: {} for g in self.grupos}
        for gen in individuo:
            clase, slot = self.clases[gen.clase_id], self.slots[gen.slot_id]
            horario[clase.grupo].setdefault(slot.dia, {})[
                f'{slot.hora_inicio}-{slot.hora_fin}'] = {
                    'materia': clase.materia, 'profesor': gen.profesor}
        return horario


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('excel')
    parser.add_argument('--semilla', type=int, default=42)
    parser.add_argument('--poblacion', type=int, default=40)
    parser.add_argument('--generaciones', type=int, default=50)
    args = parser.parse_args()
    from ..data.lector_excel import leer_excel
    ga = AlgoritmoGenetico(*leer_excel(args.excel), semilla=args.semilla)
    resultado = ga.ejecutar(poblacion=args.poblacion, generaciones=args.generaciones,
                           objetivo=0)
    print(f'Clases (horas): {len(ga.clases)} | Fitness de prueba: {resultado.fitness}')
    print(f'Generaciones: {resultado.generaciones} | Violaciones básicas: {resultado.violaciones}')
    if resultado.violaciones:
        raise SystemExit('No se encontró un horario factible; ajustar datos o búsqueda.')
    print(f'Horario convertible: {len(ga.a_horario(resultado.mejor))} grupos')


if __name__ == '__main__':
    main()
