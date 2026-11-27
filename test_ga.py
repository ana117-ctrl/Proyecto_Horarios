"""Pruebas del núcleo AG sin requerir Excel, GUI ni backend C++."""
import unittest
from collections import Counter

from src.algoritmo.ga import AlgoritmoGenetico, Gen
from src.core.modelos import Grupo, Materia, Profesor


def problema(semilla=7, **kwargs):
    grupos = [Grupo(1, 'Matutino', 'A'), Grupo(1, 'Matutino', 'B')]
    materias = [Materia('Álgebra', 1, 2, grupos)]
    profesores = [Profesor('P', ['Álgebra'], 4, 'Ambos')]
    return AlgoritmoGenetico(grupos, materias, profesores, semilla=semilla, **kwargs)


class TestGA(unittest.TestCase):
    def test_poblacion_horas_y_modelos_sin_modificaciones(self):
        ga = problema()
        poblacion = ga.poblacion_inicial(9)
        self.assertEqual(len(poblacion), 9)
        for individuo in poblacion:
            self.assertEqual([g.clase_id for g in individuo], list(range(4)))
            self.assertEqual(ga.contar_violaciones(individuo), 0)
            self.assertEqual(Counter(ga.clases[g.clase_id].grupo for g in individuo),
                             {'A': 2, 'B': 2})
        self.assertEqual(ga.profesores['P'].horas_asignadas, 0)

    def test_cruce_conserva_clases_y_padres(self):
        ga = problema()
        padres = ga.poblacion_inicial(2, heuristica=False)
        originales = tuple(padres)
        for _ in range(20):
            for hijo in ga.cruzar(*padres):
                self.assertEqual(len(hijo), 4)
                for i, gen in enumerate(hijo):
                    self.assertEqual(gen.clase_id, i)
                    self.assertIn(gen, (padres[0][i], padres[1][i]))
        self.assertEqual(tuple(padres), originales)

    def test_ambas_mutaciones(self):
        ga = problema()
        original = tuple(Gen(i, 'P', i) for i in range(4))
        movido = ga.mutar(original, 'mover')
        self.assertNotEqual(movido, original)
        intercambiado = ga.mutar(original, 'intercambiar')
        self.assertEqual(sum(a != b for a, b in zip(original, intercambiado)), 2)
        self.assertEqual(Counter(g.slot_id for g in original),
                         Counter(g.slot_id for g in intercambiado))
        self.assertEqual(tuple(g.slot_id for g in original), (0, 1, 2, 3))

    def test_reparar_duplicados_perdidas_profesor_y_slot_invalidos(self):
        ga = problema()
        roto = (Gen(0, 'Nadie', -1), Gen(0, 'P', 0), Gen(100, 'P', 0))
        reparado = ga.reparar(roto)
        self.assertEqual([g.clase_id for g in reparado], list(range(4)))
        self.assertEqual(ga.contar_violaciones(reparado), 0)

    def test_reparar_choques(self):
        ga = problema()
        roto = tuple(Gen(i, 'P', 0) for i in range(4))
        self.assertGreater(ga.contar_violaciones(roto), 0)
        self.assertEqual(ga.contar_violaciones(ga.reparar(roto)), 0)

    def test_disponibilidad_con_minutos_y_turno(self):
        grupo = Grupo(1, 'Matutino', 'A')
        p = Profesor('P', ['X'], 2, 'Ambos', {'Lunes': [('07:30', '10:00')]})
        ga = AlgoritmoGenetico([grupo], [Materia('X', 1, 2, [grupo])], [p], semilla=4)
        for gen in ga.poblacion_inicial(1)[0]:
            slot = ga.slots[gen.slot_id]
            self.assertEqual(slot.dia, 'Lunes')
            self.assertIn(slot.hora_inicio, ('08:00', '09:00'))
            self.assertEqual(slot.turno, 'Matutino')

    def test_imposible_no_se_reporta_como_exito(self):
        grupo = Grupo(1, 'Matutino', 'A')
        p = Profesor('P', ['X'], 1, 'Ambos', {'Lunes': [('07:00', '08:00')]})
        ga = AlgoritmoGenetico([grupo], [Materia('X', 1, 2, [grupo])], [p], semilla=2)
        resultado = ga.ejecutar(poblacion=4, generaciones=3)
        self.assertGreater(resultado.violaciones, 0)
        self.assertEqual(len(resultado.mejor), 2)
        with self.assertRaises(ValueError):
            ga.a_horario(resultado.mejor)

    def test_dominio_vacio(self):
        grupo = Grupo(1, 'Matutino', 'A')
        with self.assertRaisesRegex(ValueError, 'Sin profesor/slot'):
            AlgoritmoGenetico([grupo], [Materia('X', 1, 1, [grupo])], [])

    def test_torneo_con_scores_negativos(self):
        ga = problema()
        poblacion = ga.poblacion_inicial(3)
        self.assertEqual(ga.seleccionar(poblacion, [-9, -1, -5], torneo=3), poblacion[1])

    def test_fitness_externo_elitismo_y_reproducibilidad(self):
        fitness = lambda ind: -sum(gen.slot_id for gen in ind)
        a, b = problema(fitness=fitness), problema(fitness=fitness)
        ra = a.ejecutar(poblacion=7, generaciones=8, elitismo=2, tasa_mutacion=1)
        rb = b.ejecutar(poblacion=7, generaciones=8, elitismo=2, tasa_mutacion=1)
        self.assertEqual(ra, rb)
        self.assertEqual(ra.fitness, fitness(ra.mejor))
        self.assertEqual(len(ra.historial), 9)
        self.assertEqual(list(ra.historial), sorted(ra.historial))
        horario = a.a_horario(ra.mejor)
        self.assertEqual(sum(len(slots) for dias in horario.values()
                             for slots in dias.values()), 4)

    def test_fitness_constante_no_detiene_sin_objetivo(self):
        ga = problema(fitness=lambda ind: 10)
        r = ga.ejecutar(poblacion=4, generaciones=3, elitismo=0)
        self.assertEqual(r.generaciones, 3)
        r = ga.ejecutar(poblacion=4, generaciones=3, objetivo=10)
        self.assertEqual(r.generaciones, 0)

    def test_parametros_invalidos_y_fitness_no_finito(self):
        ga = problema()
        for parametros in ({'poblacion': 1}, {'elitismo': 40}, {'tasa_cruce': -1},
                           {'tasa_mutacion': 2}, {'generaciones': -1}, {'torneo': 0}):
            with self.assertRaises(ValueError):
                ga.ejecutar(**parametros)
        with self.assertRaises(ValueError):
            problema(fitness=lambda ind: float('nan')).ejecutar(poblacion=4)


if __name__ == '__main__':
    unittest.main()
