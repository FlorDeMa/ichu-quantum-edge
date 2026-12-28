# ICHU Quantum Edge: qué es, para qué sirve y para qué nos servirá

10 de diciembre de 2026

## Resumen

ICHU Quantum Edge es un sistema de monitoreo de ganado con collares IoT al que le añadimos un módulo de computación cuántica, y ya lo probamos en un procesador cuántico real de IBM (`ibm_kingston`, 156 qubits). La conclusión honesta es que hoy la parte cuántica no supera a los métodos clásicos, pero deja tres cosas valiosas: el problema bien formulado para hardware cuántico, el código listo para correr en un QPU, y mediciones reales de dónde falla y por qué.

- **Qué es:** un servicio edge en Python que recibe lecturas de collares ESP32 (temperatura, ritmo cardíaco, ubicación), genera alertas y decide a qué animales visitar primero.
- **Qué tiene de cuántico:** un clasificador de anomalías con kernel cuántico (QSVC), una optimización del despacho de visitas (QAOA y annealing) y un estimador de energía (VQE) con mitigación de errores (ZNE).
- **Qué demostramos:** a escala de rancho (1000 collares) ganan los métodos clásicos; en el chip real, el kernel decae exponencialmente con el número de compuertas, a un ritmo que cambió entre dos fechas, y nuestra mitigación redujo el error del VQE en las cuatro ejecuciones.
- **Para qué sirve:** es una base rigurosa para saber cuándo vale la pena usar cuántica, y un portafolio que muestra el ciclo completo: modelar, simular, medir en hardware e interpretar con honestidad.

Repositorio: [github.com/FlorDeMa/ichu-quantum-edge](https://github.com/FlorDeMa/ichu-quantum-edge), versión v1.9.0.

## El problema: cuidar ganado a distancia

En un rancho grande nadie puede revisar a cada animal todos los días, así que una fiebre o un animal extraviado se detecta tarde. ICHU coloca un collar con sensores en cada animal y procesa sus lecturas cerca de la granja (en el *edge*), sin depender de una conexión constante a la nube.

El sistema tiene que resolver tres preguntas cada vez que llegan datos:

1. **¿Esta lectura es anormal?** Por ejemplo, una temperatura sobre 40 °C o un ritmo cardíaco fuera de rango. Es un problema de clasificación.
2. **¿A qué animales visito primero?** Con pocas personas para salir al campo, hay que elegir los de mayor riesgo sin recorrer distancias enormes. Es un problema de optimización combinatoria.
3. **¿Qué tan grave es el estado del animal?** Se resume en un número de estrés que combina los sensores. Es un problema de estimar una energía mínima.

Las tres preguntas tienen una versión clásica y una versión cuántica conocida, y por eso este proyecto sirve para compararlas en un caso real y no en un ejemplo de libro.

## Qué construimos

El sistema une collares IoT, un servicio edge y un contexto cuántico separado, y cada módulo cuántico responde una de las tres preguntas del rancho.

![Del collar Wokwi al panel de alertas, pasando por el edge y su contexto cuántico](img/architecture.png)

Las lecturas viajan del collar al servicio edge, que genera las alertas para el panel. El contexto cuántico está aislado del resto (diseño por contextos, DDD), así que se puede experimentar con él sin poner en riesgo las alertas de producción. Sus circuitos corren igual en tres lugares: el simulador Aer (sin ruido), un chip falso con ruido (`fake_fez`) y un QPU real de IBM.

- **QSVC (clasificador con kernel cuántico):** decide si una lectura es anormal comparando su parecido con lecturas normales mediante un circuito cuántico.
- **QAOA y annealing:** eligen qué animales visitar primero equilibrando riesgo y distancia. Se compararon con búsqueda local, búsqueda tabú y un solver exacto.
- **VQE con ZNE:** calcula el índice de estrés como la energía mínima de un Hamiltoniano y corrige parte del ruido del chip con extrapolación a ruido cero.

Los collares y el panel se simulan en Wokwi con firmware real de ESP32, y el sistema sigue siendo 100 % compatible con ese firmware.

## Para qué sirve hoy

Hoy el módulo cuántico no hace que el rancho funcione mejor que con métodos clásicos: su valor está en lo que permite saber y hacer. Las alertas de producción siguen usando reglas y algoritmos clásicos, que son rápidos y fiables.

| Qué aporta | Por qué importa |
| --- | --- |
| Problemas reales escritos en lenguaje cuántico | El despacho de visitas ya está formulado como QUBO e Ising, el formato que entienden QAOA y los *annealers*. Ese paso suele ser lo más difícil. |
| Código listo para hardware | Los mismos circuitos corren en simulador, en un dispositivo falso con ruido y en un QPU de IBM con un solo comando. |
| Mediciones honestas | Sabemos con números dónde gana lo clásico, cuánto ruido mete el chip y qué tanto lo corrige la mitigación. |
| Una forma de decidir | Antes de gastar tiempo de QPU se simula con el ruido calibrado del chip, y esa simulación acertó en la prueba real. |
| Calidad de ingeniería | Arquitectura por contextos (DDD), 294 pruebas automáticas, CI en GitHub y versiones con git flow. |

En resumen, hoy sirve como laboratorio confiable: responde «¿conviene la cuántica aquí?» con datos en lugar de suposiciones.

## Qué pasa a gran escala: 1000 collares

Al crecer a 1000 collares, los métodos clásicos siguen encontrando la mejor respuesta en milisegundos, mientras que el *annealing* con la formulación cuántica se queda entre 8 % y 21 % por detrás. El estudio eligió 100 visitas entre 1000 animales y promedió 3 rebaños aleatorios.

| Método (1000 collares, 100 visitas) | Distancia al mejor resultado, peso 0.25 | Distancia al mejor resultado, peso 1.0 | Tiempo |
| --- | --- | --- | --- |
| Búsqueda local con intercambios (clásico) | 0.0 % | 0.0 % | 0.01 a 0.06 s |
| Búsqueda tabú de Ocean (clásico) | 0.0 % | 0.0 % | 1.2 s |
| Elegir solo por riesgo (clásico) | 0.2 % | 4.1 % | menos de 0.01 s |
| *Simulated annealing* sobre el QUBO | 8.1 % | 21.1 % | 3 a 4 s |
| MILP exacto (HiGHS, límite 30 s) | 46.1 % | 56.3 % | 30 s, sin terminar |

![Distancia al mejor resultado según el tamaño del rebaño, por método](img/dispatch-scaling.png)

El "peso" indica cuánto importa la distancia frente al riesgo. Lo que aprendimos:

- **El problema se vuelve difícil, pero una heurística clásica lo resuelve.** El método exacto deja de terminar a partir de 100 a 200 collares; la búsqueda local llega a la misma respuesta casi al instante.
- **La forma de escribir la restricción frena al annealing.** Cambiar un animal por otro obliga a pasar por un estado que paga una penalización, y el algoritmo se queda atascado. Un QPU de annealing usa la misma dinámica, así que tendría el mismo problema. La siguiente prueba justa es un solver que respete la restricción, como el CQM híbrido de D-Wave.
- **El kernel cuántico se concentra de forma exponencial.** Con más qubits, todos los pares de lecturas parecen igual de distintos: la variación del kernel cae de 0.05 con 2 qubits a 0.0000001 con 16. Distinguir lecturas en hardware pediría unas 8000 mediciones por par, contra unas 1200 si se reduce la escala de las variables.

![Variación del kernel según el número de qubits](img/kernel-concentration.png)

La conclusión: a escala de rancho gana lo clásico, y ahora sabemos exactamente qué dos cosas habría que arreglar (la codificación de la restricción y la concentración del kernel) para que la versión cuántica valga la pena.

## Resultados en un chip cuántico real

El 10 de diciembre de 2026 corrimos los tres experimentos en `ibm_kingston`, un procesador IBM Heron de 156 qubits, y la simulación con el ruido calibrado del chip predijo cada resultado con un margen de unos 0.03. El trabajo del kernel y del QAOA usó 16 segundos de QPU del plan gratuito.

El 28 de diciembre repetimos las mediciones y la simulación ya no coincidió: la diferencia llegó a 0.164 en el kernel. El detalle y los datos crudos están en [`quantum-hardware-repeat.md`](quantum-hardware-repeat.md).

![Valor del kernel: exacto, simulado con el ruido del chip y medido en ibm_kingston](img/hardware-kernel.png)

Con 2 y 4 qubits el kernel conserva su forma. Con 8 qubits, adaptar el circuito a la red del chip lo lleva a 177 compuertas de dos qubits y el kernel pierde casi la mitad de su valor (de 0.37 a 0.20): por eso el clasificador cuántico aún no conviene en hardware con muchas variables.

| Experimento | Sin ruido | Simulación con ruido | ibm_kingston |
| --- | --- | --- | --- |
| QAOA: elige el despacho óptimo (al azar: 6.2 %) | 13.5 % | 12.5 % | 12.2 % |
| QAOA: elige 2 collares como se pide (al azar: 37.5 %) | 72.4 % | 70.0 % | 70.0 % |
| VQE: error de energía sin mitigar | 0 | – | 0.068 |
| VQE: error con nuestro ZNE | 0 | – | 0.049 |
| VQE: error con el ZNE de IBM | 0 | – | 0.076 |

- **El QAOA resistió el ruido:** con solo 18 compuertas de dos qubits, el chip encontró el óptimo casi tan seguido como sin ruido, el doble que adivinando.
- **Nuestra mitigación ayudó:** el ZNE con plegado de compuertas redujo el error del VQE un 28 %. El ZNE de IBM no mejoró en esta corrida, pero con una sola corrida no se puede decir cuál es mejor.
- **La simulación con ruido es confiable para planificar:** permite saber antes de gastar tiempo de QPU si un experimento vale la pena.

Los IDs de los trabajos (`dccvtjco4aoc73fgqgi0`, `dcd15q8290vc7396bj3g`, `dcd19jko4aoc73fgshmg`) permiten verificar la corrida en IBM Quantum Platform. Las tablas completas están en [quantum-hardware.md](quantum-hardware.md).

## Para qué nos servirá

A futuro sirve como base técnica lista para cuando el hardware cuántico mejore.

**Cuando el hardware mejore.** Los chips actuales pierden calidad con circuitos profundos; los próximos, con menos ruido y corrección de errores, irán quitando ese límite. Como el proyecto ya mide la calidad en cada experimento, bastará volver a correr el mismo comando en un chip nuevo para saber si cruzó el umbral.

**Siguientes pasos concretos:**

- [ ] Probar el despacho con un solver que respete la restricción (CQM híbrido de D-Wave), cuando se resuelva el acceso a Leap.
- [ ] Reducir la profundidad del kernel: menos repeticiones del mapa de variables y una disposición de qubits que siga la red del chip.
- [ ] Repetir la corrida en hardware varias veces para comparar con rigor nuestro ZNE y el de IBM.
- [ ] Probar QAOA con más capas (p = 2 o 3) y ver si mejora sin que el ruido se lo coma.
- [ ] Actualizar el video promocional y las diapositivas con los resultados en hardware real.

## Glosario

| Término | Qué significa aquí |
| --- | --- |
| Qubit | Unidad de información cuántica; `ibm_kingston` tiene 156. |
| QPU | Procesador cuántico: el chip real, en este caso de IBM. |
| Edge | Procesar los datos cerca de donde se generan (la granja), no en la nube. |
| QSVC y kernel cuántico | Clasificador que mide qué tan parecidas son dos lecturas usando un circuito cuántico. |
| QUBO e Ising | Formas de escribir un problema de elegir sí o no para cada animal, que entienden los algoritmos cuánticos de optimización. |
| QAOA | Algoritmo cuántico que busca buenas soluciones de un QUBO alternando dos tipos de compuertas. |
| Annealing | Método que "enfría" el sistema poco a poco hacia la solución de menor costo; puede ser clásico o cuántico. |
| VQE | Algoritmo híbrido que estima la energía mínima de un sistema ajustando un circuito. |
| ZNE | Mitigación de errores: se repite el circuito con más ruido a propósito (1x, 3x, 5x) y se extrapola al caso sin ruido. |
| Compuerta de dos qubits | La operación más ruidosa del chip; cuantas más tiene un circuito, peor el resultado. |
| Simulación con ruido del dispositivo | Simulación en computadora que imita los errores medidos del chip real. |

## Cómo reproducirlo

Todo corre desde la carpeta del repositorio, con el entorno virtual de Python:

```powershell
.\.venv\Scripts\python -m unittest discover -s tests
.\.venv\Scripts\python scripts\run_scalability_benchmark.py --output docs\quantum-scalability.md
.\.venv\Scripts\python scripts\save_ibm_account.py
.\.venv\Scripts\python scripts\run_ibm_hardware.py --fake
.\.venv\Scripts\python scripts\run_ibm_hardware.py
```

En orden: las pruebas, el estudio de 1000 collares (unos 12 minutos), guardar la llave de IBM fuera del repositorio, el ensayo gratuito con un chip simulado y la corrida real, que pide confirmación antes de enviar. Los resultados completos están en [quantum-scalability.md](quantum-scalability.md) y [quantum-hardware.md](quantum-hardware.md).
