# Experimenta Prop · reglas obligatorias de trabajo

Este archivo recoge los objetivos y acuerdos del Portafolio Prop. Antes de
investigar, explicar, editar, desplegar o lanzar una ejecución que afecte al
laboratorio, leer este archivo completo. Actualizarlo en el mismo commit que
cualquier cambio del laboratorio. Registrar la fecha y el origen del cambio.
Si cambia un acuerdo, actualizar su sección. Si se conservan los acuerdos,
anotar aquí qué se cambió. Las notas
históricas de [`prop_experiment.md`](prop_experiment.md) documentan lo que se
probó en su momento. Las instrucciones posteriores y explícitas del usuario
mandan y se incorporan a este archivo.

## Objetivo

- Alcanzar el mínimo configurado de aprobaciones por mes completo en fase 1
  (15 por defecto),
  dentro del presupuesto disponible, con lotes ejecutables y señales
  disponibles en tiempo real. Contar por fecha de aprobación y conservar los
  meses sin aprobaciones. Los meses parciales se muestran en el informe y
  cuentan en el total.
- La fase 1 se supera sólo si cada mes completo llega al mínimo guardado
  con la criba y la campaña cumple todos los requisitos de ventana OHLC,
  presupuesto, contratos,
  apalancamiento y margen intradía. Si falta evidencia o la cartera queda
  por debajo, mostrar el resultado de búsqueda con su veredicto y mantener
  bloqueado el lanzamiento de MT5.
- Entre carteras viables, minimizar la suma de los déficits mensuales al
  cuadrado respecto al mínimo. Un mes por encima del mínimo no compensa el
  déficit de otro.
  Los desempates son más meses que alcanzan 15, más aprobaciones totales,
  menor mediana de días naturales desde la activación, tasa de aprobación,
  margen libre mínimo y progreso observado hacia el objetivo.
- Mostrar el número de cuentas iniciadas, aprobadas, falladas y pendientes,
  por mes y en total. El máximo de compras por presupuesto es un techo
  contable. Medir aparte el ritmo real de aprobaciones por mes.
- Fondeo y retiros son otra etapa. Las aprobaciones en la ventana de selección
  se presentan como resultado de búsqueda. Las validaciones se informan por
  separado con sus fechas, datos, modelos y resultado.

## Campaña y presupuesto

- El caso de trabajo es The5ers Hyper Growth de una fase, cuenta simulada de
  5.000 € y presupuesto de 1.000 € por mes. Usar el coste configurado de 52 €
  para ese caso. La valoración del laboratorio se hace en EUR y utiliza las
  cotizaciones observadas. Si se estudia otro perfil o cambian las condiciones
  de la cuenta concreta, registrar el cambio y su evidencia antes de aplicarlo.
- Las reglas del caso son objetivo del 10 %, stop-out estático del 6 % y
  pausa diaria del 3 %. Una pausa diaria deja la evaluación activa. La cuenta
  puede aprobar en el momento en que el saldo alcanza el objetivo.
- Con evidencia intradía, comprar y activar la siguiente evaluación al
  aprobar la anterior, si alcanza el presupuesto. Tras perder se aplica la
  hora acordada desde el stop-out. El presupuesto se repone al siguiente mes.
  El cobro y el reloj empiezan al activar la cuenta. Las aperturas se
  procesan según llegan. Excluir las operaciones que ya estaban abiertas
  antes de la activación. Una cuenta activa sin su primera apertura figura
  «En curso · aún sin operaciones».
- En OHLC de fase 1, dentro de un mismo instante, el cierre que aprueba
  precede a las nuevas aperturas del grupo. Si hay presupuesto, la siguiente
  evaluación recibe las aperturas que quedaron pendientes. Cada apertura se
  ejecuta como máximo una vez. La criba y el informe usan esa misma secuencia.
  La aceptación exige evidencia de que se usó ese relevo. Una criba guardada
  con un simulador anterior puede reanudarse tras reproducir su composición.
- En fase 1, reproducir aperturas, cierres y cotizaciones FX en el reloj
  de campaña de ICTrading y AXI. Convertir las horas de los informes de
  RoboForex desde su calendario europeo antes de agrupar por día o mes.
  ICTrading y AXI cambian con Nueva York. RoboForex ajusta sus sesiones
  cuando Europa y EE. UU. cambian en fechas distintas. [ICTrading](https://www.ictrading.com/en/more/education/blog/our-blogs/us-daylight-savings-and-server-time-changing-to-gmt-3-2026), [AXI](https://help.axi.com/en-US/axiv2--axicorp-prod/article/EZbfsC4u-what-are-the-trading-hours-for-forex-pairs-and-cfds), [RoboForex marzo de 2025](https://roboforex.com/about/company/news/show/8055-schedule-trade-changes-10032025/), [RoboForex marzo de 2026](https://roboforex.com/about/company/news/show/8074-schedule-trade-changes-09032026/).

## Lotes y margen

- Desde el 2026-12-14, por indicación del usuario, la campaña nueva usa
  Forex 1:30 y metales e índices 1:7,5, según la
  [ficha oficial de Hyper Growth](https://www.the5ers.com/faqs/what-is-the-leverage-in-the-hyper-growth-program/).
  Los resultados guardados conservan sus propios lotes y el apalancamiento
  histórico. El 1:25 anterior sirve para reproducir sus cifras. Antes de usar
  una cuenta concreta, confirmar la especificación de sus símbolos en destino.
- Usar contrato, paso de lote y exposición equivalente en el bróker de
  origen y en el destino. Para cada apertura, comprobar el margen de todas
  las posiciones que coinciden en el tiempo contra el patrimonio y el margen
  libre de ese instante. Los picos individuales de estrategias sirven para
  medirlas por separado. La simulación conjunta decide la viabilidad.
- Informar los momentos de margen máximo y margen libre mínimo con fecha,
  patrimonio, posiciones, lotes y margen utilizado. Separar lo observado en
  OHLC de lo verificado en el MT5 de destino. Solo usar un colchón adicional
  como condición si se ha acordado y registrado con el usuario.

## Motores y comparación

- V1, V2, V3 y V4 son búsquedas independientes. Cada motor ejecuta su propia
  búsqueda y prescinde de las carteras, lotes y puntuaciones de los demás
  como punto de partida o resultado mínimo. Se pueden
  compartir la campaña, la valoración de margen, las fuentes, la caché de
  informes y las primitivas de evaluación de propuestas.
- V4 mide por cuenta y mes el tiempo hasta la primera apertura, el tiempo
  hasta la resolución, las pausas y el relevo tras stop-out. Usa las esperas
  y los ciclos largos de sus meses flojos para ordenar propuestas. Cada
  ajuste vuelve a pasar la campaña completa con la puntuación y la meta
  vigentes. El contraste M1 se hace con barras disponibles de origen y
  declara los minutos con cobertura completa, parcial o ausente. Estima
  patrimonio y margen en esos cierres manteniendo la última conversión FX.
  Es evidencia diagnóstica de fase 1.
- V2 y V3 deben buscar una mejora real en cumplimiento mensual, aprobaciones y
  rapidez. Comparar ambos motores en ejecuciones separadas con el mismo pool,
  periodo, presupuesto, precios, reglas de ejecución y criterio de evaluación. Informar los
  meses que llegan al mínimo, aprobaciones, mediana, margen libre mínimo, rechazos,
  propuestas evaluadas y tiempo de cálculo. Si un motor pierde en alguna medida,
  conservar el resultado de la comparación. La mejora se demuestra con datos.
- El selector «Motor de búsqueda» permite elegir el motor cuando el
  laboratorio está libre. Durante el cálculo muestra el motor activo y queda
  bloqueado. El encabezado muestra el motor activo y, al quedar libre, el
  motor del resultado guardado. Guardar los demás ajustes conserva la
  preferencia del motor.
- «Aprobaciones mínimas por mes» acepta enteros positivos. Una criba
  conserva la meta que se le asignó al empezar y la recomposición usa esa
  misma meta. Los resultados anteriores conservan 15.

## Fases y verificación

1. Construir con OHLC OOS entre el 01-01-2025 y el 20-05-2026 inclusive.
   Las fuentes son candidatas con Final Tick 6M aceptado, seeds UBS con su
   Final Tick 6M aceptado y sets de portafolios manuales. Se pueden combinar
   brókeres. Aplicar los filtros configurados, incluida la cuarentena.
2. Congelar composición y exposición. Comparar OHLC M1 y Every Tick del
   20-11-2025 al 20-11-2026 en los agentes de origen. Cuando una exclusión
   obliga a recomponer, validar la revisión nueva antes de continuar. Lanzar
   la fase 2 sólo mediante «Ejecutar fase 2».
   «Detener» envía la orden al agente indicando la comprobación activa y
   espera a que el agente termine antes de dar la fase por cancelada.
3. Medir la composición validada en 2020–2024 sin reoptimizar. La fase
   histórica arranca cuando han terminado correctamente los controles MT5
   de la revisión. La fase 3 se puede lanzar desde su botón o encadenar al
   final de una fase 2 correcta con el ajuste existente.

Antes de cerrar una tarea, comprobar el cambio con pruebas focalizadas y,
cuando afecte a resultados, contrastarlo con una reproducción identificable.
Distinguir en la entrega lo desplegado, lo verificado, los cálculos aún en
curso y las limitaciones de datos. No actualizar resultados guardados
presentándolos como ejecuciones nuevas.

## Últimos acuerdos

- **2026-12-15, implementación.** Excluir un set desde la gestión por símbolo
  de Experimenta Prop pregunta antes a qué portafolios guardados del bróker
  alcanza, y la exclusión llega a todos ellos. Es el diálogo compartido con
  UBS; los acuerdos del laboratorio se conservan.
- **2026-12-14, usuario.** Diagnosticar las carteras de 130 y equilibrada
  en un motor V4, con foco en diciembre y los meses flojos. Contrastar M1
  disponible, mantener 15 aprobaciones por mes completo y seguir en fase 1.
  Actualizar el perfil a Forex 1:30 y metales e índices 1:7,5.
- **2026-12-14, diagnóstico.** Con el 1:25 histórico se reproducen las
  130 y 113 aprobaciones con el inventario de 3.003 estrategias del manager.
  En diciembre de 2025, la mediana desde la primera
  apertura hasta la resolución fue 96,16 y 80,55 horas, frente a 2,45 y
  2,07 horas hasta la primera apertura. Quedaron 636 € y 584 € del mes.
  Los mismos lotes al 1:7,5 registraron 4.462 y 2.424 rechazos y quedan fuera
  por margen. El M1 de origen cubre sólo parte de los intervalos. En la
  cartera de 130, el cierre M1 del 10 de diciembre a las 10:47 dejó el
  patrimonio estimado por debajo de la pausa que el replay registró a las
  11:40:40. Es un contraste de fase 1 con el mismo libro de posiciones.
  Los informes se guardaron en `runtime/prop_v4_diagnostico_carteras.json`
  y `runtime/prop_v4_diagnostico_m1.json`.
- **2026-12-14, comparación parcial.** Sobre 24 estrategias del mismo
  inventario, con el apalancamiento nuevo y la campaña completa, V3 y V4
  obtuvieron 21 aprobaciones, mediana de 15 días, ningún rechazo y los
  mismos recuentos en los 16 meses completos. V3 comparó 42.509 propuestas
  en 256,27 s y V4 42.422 en 231,48 s. La comparación se conserva en
  `runtime/prop_v4_muestra_independiente.json`.
- **2026-12-13, diagnóstico.** Trasladar a la cartera de 113 ajustes de lote
  asociados a los cierres de diciembre produjo una candidata con cinco
  aprobaciones en ese mes. Proteger diciembre en otras 478 propuestas
  dejó 109 aprobaciones totales, 104 en meses completos, 15 stop-outs,
  47,02 € de margen libre mínimo y cero rechazos. Julio de 2025 dio tres
  aprobaciones y el déficit mensual cuadrático fue 1.218. El punto para
  reproducir ese diagnóstico es
  `runtime/prop_v3_desde_113_13dic_diciembre_cinco_continua.json`. La cartera
  de 115 aprobaciones conserva el mejor déficit de la continuación, 1.133.
- **2026-12-13, verificación.** La búsqueda desde 113 encontró una cartera
  de 115 aprobaciones con el inventario de 3.003 estrategias confirmado en
  el manager. Las dos aprobaciones adicionales pertenecen al mayo parcial
  de 2026. La campaña completa reprodujo 18 stop-outs, mediana de cuatro
  días, 221,02 € de margen libre mínimo y cero rechazos por margen. El punto reanudable queda en
  `runtime/prop_v3_desde_113_13dic_verificada.json`. Conserva 109 aprobaciones
  en los meses completos, cuatro en diciembre de 2025 y cero de 16 meses
  con el mínimo de 15.
- **2026-12-13, verificación.** La continuación solicitada desde la cartera
  de 113 comparó 816 propuestas con el inventario del manager. Reprodujo
  114 aprobaciones y 17 stop-outs, con mediana de cuatro días, 217,30 € de
  margen libre mínimo y cero rechazos. La aprobación adicional corresponde
  al mayo parcial de 2026. Los meses completos conservan 109 aprobaciones
  y diciembre de 2025 queda en cuatro. El punto de la continuación exacta
  es `runtime/prop_v3_desde_113_13dic_nativa.json`.
- **2026-12-12, verificación.** La última ronda desde la cartera de 104
  verificó 113 aprobaciones totales, 109 en meses completos, tras otras
  59.105 propuestas desde la de 111. Conservó nueve en marzo de 2025 y
  once en marzo de 2026. La mediana bajó de cinco a cuatro días frente al
  punto de 104 y el déficit mensual cuadrático bajó de 1.282 a 1.133. El
  manager devolvió las mismas 3.003 estrategias, fechas y operaciones.
  La reproducción con ese inventario dio 18 stop-outs, 215,66 € de margen
  libre mínimo y cero rechazos. Diciembre terminó con cuatro aprobaciones,
  tres stop-outs y 636 € disponibles. El veredicto sigue en cero de 16 meses
  completos en meta. El punto reanudable con ambos marzos protegidos es
  `runtime/prop_v3_desde_104_verificado_inventario_actual.json`.
- **2026-12-12, verificación.** La continuación desde 111 obtuvo 112
  aprobaciones, con 109 en los meses completos, y llevó septiembre de
  2025 de seis a siete. El punto intermedio
  `runtime/prop_v3_desde_104_ronda_mensual.json` reprodujo 17 stop-outs,
  mediana de cinco días, 165,92 € de margen libre mínimo y cero rechazos.
  Conservó nueve y once en los dos marzos. Diciembre quedó en cuatro, con
  636 € de presupuesto mensual sin usar en la cartera de 111.
- **2026-12-12, verificación.** En la continuación exacta desde 111, el
  recorrido habitual comparó 717 propuestas con el inventario del manager.
  El modo `--combine-observed` comparó 718 con la copia verificada del
  inventario. Los dos conservaron el recuento de cada mes y llegaron a
  207,59 € de margen libre mínimo. La opción queda disponible para
  continuaciones de V3.
- **2026-12-12, implementación.** `--combine-observed` permite que V3
  reserve parte de la continuación a pares de ajustes que ya elevaron
  algún recuento mensual en la simulación. La estimación mensual sólo ordena
  qué pares probar. Cada combinación se vuelve a simular en la campaña
  completa con margen intradía y el mismo criterio de fase 1. El modo queda
  guardado en el punto de continuación.
- **2026-12-12, verificación.** La continuación solicitada desde la cartera
  de 104 combinó ajustes de lote por su efecto medido en los meses de la
  campaña. Tras 96.917 propuestas, el simulador oficial reprodujo 111
  aprobaciones, 18 stop-outs, mediana de cinco días y 203,57 € de margen
  libre mínimo con cero rechazos. Seis meses completos mejoraron. Marzo
  de 2025 conservó nueve, marzo de 2026 subió a once y diciembre de 2025
  quedó en cuatro. El déficit mensual cuadrático bajó de 1.282 a 1.150.
  El punto reanudable es `runtime/prop_v3_desde_104_a_111.json`. El veredicto
  sigue en cero de 16 meses completos con el mínimo de 15.
- **2026-12-12, verificación.** Tras comparar 196.289 carteras que exploran
  recuentos de marzo, la mejor por déficit con nueve aprobaciones en marzo
  de 2025 obtuvo 104 totales, 18 stop-outs y 28,96 € de margen libre mínimo.
  Otras 319 propuestas de la continuación oficial conservaron esos recuentos
  y elevaron el margen libre mínimo a 97,28 €. El punto reanudable es
  `runtime/prop_v3_marzo_9_reanudado.json`. La
  candidata con ocho en marzo de 2025 y once en marzo de 2026 obtuvo 107
  totales, con 20 stop-outs y 44,78 € de margen libre mínimo. Queda en
  `runtime/prop_v3_marzo_8_mejor_campana.json`. La reproducción de ambas
  dio cero rechazos por margen y ningún mes en la meta de 15.
- **2026-12-12, verificación.** La candidata que conserva nueve aprobaciones
  en marzo de 2025 y diez en marzo de 2026 subió a 102 en toda la campaña,
  con 18 stop-outs, mediana de cinco días y 63,29 € de margen libre mínimo.
  El punto reanudable es `runtime/prop_v3_marzo_9_margen_63.json`. La
  candidata que protege siete en marzo de 2025 alcanzó 110 en total y 12
  stop-outs. Ambas se volvieron a reproducir con cero rechazos por margen.
  El veredicto de fase 1 sigue en cero de 16 meses completos en meta.
- **2026-12-12, verificación.** Una cartera de V3 llegó a nueve aprobaciones
  en marzo de 2025 y 96 en toda la campaña, con 18 stop-outs, mediana de seis
  días, 8,13 € de margen libre mínimo y cero rechazos. Se reprodujo con el
  inventario verificado y quedó en `runtime/prop_v3_diagnostico_marzo_9.json`.
  La continuación local validada en el manager comparó 358 carteras y
  conservó las siete aprobaciones del punto de partida de marzo de 2025.
  La cartera equilibrada conserva las 113 aprobaciones con 112,32 € de
  margen libre mínimo tras otras 444 comparaciones. Las tres ejecuciones
  mantienen pendiente el objetivo de 15 en todos los meses completos.
- **2026-12-12, implementación.** La continuación local de una cartera de V3
  permite proteger el número de aprobaciones ya verificado en uno o varios
  meses completos con `--preserve-months`. El punto de continuación conserva
  esa selección. Con cada mejora guardada, la protección usa el nuevo
  recuento de esos meses. Las propuestas se evalúan en la campaña completa
  con los requisitos de fase 1 y el mismo criterio de puntuación.
- **2026-12-12, verificación.** La búsqueda de aportes para marzo de 2025
  midió el margen libre durante los solapamientos de posiciones en toda la
  campaña. La cartera equilibrada conserva las 113 aprobaciones, 12 stop-outs,
  un mínimo de seis aprobaciones por mes completo y cero rechazos. Su margen
  libre mínimo subió de 76,38 € a 111,08 € en `runtime/prop_v3_piso_relevo_intradia.json`.
  La cartera de menor déficit conserva 130 aprobaciones, 23 stop-outs y cero
  rechazos en `runtime/prop_v3_relevo_intradia.json`. Ambas se reprodujeron
  con el inventario verificado y tienen cero meses en la meta de 15.
- **2026-12-12, diagnóstico.** En la cartera de 130 faltaban 51,49 € de saldo
  realizado el 19 de marzo de 2025 para aprobar unos dos días y medio antes.
  Activar una cuenta de forma hipotética en ese instante produjo un stop-out
  antes de las mismas dos aprobaciones de fin de mes. La búsqueda de ajustes
  de lote basados en el saldo observado y el orden de los cierres mantuvo seis
  aprobaciones en marzo en ambas carteras.
- **2026-12-12, verificación.** Trasladar ajustes de lote de las candidatas
  de marzo dio 113 aprobaciones y 12 stop-outs a la cartera equilibrada.
  Enero de 2025 subió de seis a siete, el mínimo mensual quedó en seis y
  la mediana en cuatro días. La mejor cartera por déficit conserva 130
  aprobaciones, con 23 stop-outs y cero rechazos por margen. El punto de
  diagnóstico `runtime/prop_v3_diagnostico_marzo_7.json` obtuvo siete en
  marzo y 103 totales, también con margen verificado en toda la campaña.
- **2026-12-12, diagnóstico.** Una composición ajustada con la campaña
  limitada a marzo de 2025 consiguió 11 aprobaciones y una mediana de 2 días.
  Sus lotes causaron 525 rechazos de apertura por margen al reproducir la
  campaña completa. Tras reducir exposiciones según los incumplimientos
  observados, otra composición obtuvo ocho en marzo, 79 en total, 14
  stop-outs y cero rechazos, con 180,58 € de margen libre mínimo. El punto
  verificado queda en `runtime/prop_v3_diagnostico_marzo_8.json`. La cartera
  de 130 conserva un resultado global mejor y seis en marzo.
- **2026-12-12, diagnóstico.** La lectura del inventario del manager
  confirmó las mismas 3.003 estrategias elegibles. Entre 107 carteras
  viables archivadas se repitió la mejor observada de cada mes. Marzo de
  2025 fue el mes con la menor cifra de esas mejores carteras, con seis.
  En la candidata de 130 aprobaciones, las seis cuentas de marzo cerraron
  aprobadas y quedaron 688 € sin usar. Dos evaluaciones tardaron más de
  siete días. El déficit de ese mes está en la duración de las evaluaciones.
  La búsqueda posterior conservó las 130 aprobaciones con 24 stop-outs y
  los mismos recuentos en los meses completos.
- **2026-12-12, verificación.** Combinar en una cartera fija varios ajustes
  de lote estimados a partir de sus efectos mensuales mantuvo las 130
  aprobaciones de la mejor candidata y redujo sus stop-outs de 27 a 25.
  La reproducción exacta obtuvo los mismos recuentos en los meses completos,
  con un mínimo de cuatro y cero rechazos por margen. El punto equilibrado
  mantuvo 112 aprobaciones, 12 stop-outs y un mínimo de seis, con 134,59 €
  de margen libre mínimo. Ambos puntos se pueden reanudar y mantienen
  pendiente el veredicto de fase 1.
- **2026-12-11, usuario.** Continuar la búsqueda de fase 1 con el inventario
  de sets disponible. La generación de nuevos sets queda fuera de esta
  búsqueda. Se conserva el objetivo de al menos 15 aprobaciones por mes
  completo y el criterio de elegibilidad del inventario.
- **2026-12-11, verificación.** La criba independiente de V3 con el relevo
  corregido comparó 120.448 composiciones. Obtuvo 84 aprobaciones, 46
  stop-outs, mediana de 5 días, margen libre mínimo de 32,33 € y cero de
  los 16 meses completos en meta. La reproducción exacta quedó en
  `runtime/prop_bench/v3_completo_relevo_intradia.json`. Su punto de partida
  fue el inventario de 3.003 estrategias, sin una cartera inicial.
- **2026-12-11, verificación.** La búsqueda que protege el mínimo dejó una
  cartera con 112 aprobaciones, 12 stop-outs y al menos seis aprobaciones
  por mes completo. Los puntos de continuación actualizados se volvieron
  a simular para acreditar el relevo intradía. Solo quedó pendiente el
  objetivo mensual en el veredicto de ambas carteras.
- **2026-12-11, verificación.** La reproducción con el inventario del
  manager confirmó 130 aprobaciones, 27 stop-outs y cero rechazos para la
  mejor cartera. La continuación comparó 420 composiciones en 66,09 segundos
  después de cargar las fuentes. Con el mínimo protegido, comparó 1.593
  composiciones en 304,02 segundos y mantuvo 112 aprobaciones, 13 stop-outs
  y seis aprobaciones en cada mes menos favorable. La criba del laboratorio
  se considera pendiente hasta llegar al mínimo en los 16 meses completos.
- **2026-12-11, diagnóstico.** Una cartera de V3 llegó a 14 en enero de 2026
  con margen verificado en toda la campaña. Obtuvo 129 aprobaciones en total
  y tres en diciembre de 2025. En enero tuvo stop-outs el día 16 y el día 30.
  La última aprobación llegó el día 30 a las 19:44:20 del reloj de campaña.
  La cuenta que se activó a continuación cayó en stop-out a las 20:41:40.
  `runtime/prop_bench/target15_fast_candidate_743.json` conserva esta
  composición para reproducir el diagnóstico.
- **2026-12-11, implementación y verificación.** La preparación intradía
  usa una ordenación estable para reunir los eventos de cada día. En
  cuatro pasadas alternadas de 80 propuestas iguales conservó la misma
  cartera y puntuación, con una media de 17,03 segundos frente a 17,96.
- **2026-12-11, implementación.** `--preserve-monthly-minimum` conserva el
  menor recuento mensual del punto que se está continuando. Si una propuesta
  eleva ese mínimo y mejora el criterio habitual de fase 1, el nuevo mínimo
  queda protegido durante el resto de la búsqueda. El modo se guarda junto
  con la semilla y se recupera al reanudar el punto de continuación.
- **2026-12-11, implementación y verificación.** La simulación reutiliza
  la valoración del patrimonio y del margen al añadir posiciones a un grupo
  con las mismas cotizaciones. Recalcula la cuenta cuando un cierre cambia
  el saldo. Cuatro pasadas alternadas de 80 propuestas iguales conservaron
  la misma composición, recuento mensual y valoración. El tiempo medio bajó
  de 17,33 a 15,31 segundos. El contraste con la simulación de diagnóstico
  coincidió en 412 composiciones, incluidas 211 excluidas por margen.
- **2026-12-11, verificación.** La continuación halló una cartera con
  130 aprobaciones, 27 fallos y mediana de 4 días. De ellas, 124 pertenecen a
  los 16 meses completos y seis al mayo parcial de 2026. El peor mes sigue
  siendo diciembre de 2025, con cuatro. La cartera equilibrada conserva
  112 aprobaciones y un mínimo de seis. Son puntos experimentales separados
  del resultado publicado del laboratorio.
- **2026-12-11, verificación.** Con el relevo intradía corregido, el
  simulador verificó una cartera de V3 con 129 aprobaciones, 26 fallos y
  mediana de 4 días. La cartera que maximiza el mínimo de cada mes obtuvo
  112 aprobaciones, 13 fallos, mediana de 4 días y un mínimo de seis.
  Ambas tuvieron cero rechazos por margen y 0 de 16 meses completos en meta.
  Los puntos de continuación actualizados se guardan en
  `runtime/prop_v3_relevo_intradia.json` y
  `runtime/prop_v3_piso_relevo_intradia.json`.
- **2026-12-11, verificación.** La criba completa de V3 con relojes
  alineados obtuvo 84 aprobaciones, 46 fallos, mediana de 4,5 días y cero
  rechazos por margen en 118.166 propuestas y 3.455,26 segundos. En el
  mismo inventario de 3.003 estrategias, reproducir los lotes de la mejor
  cartera experimental dio 126 aprobaciones, 24 fallos y mediana de 4
  días. Su recuento bajó en marzo, abril y mayo de 2025. La cartera
  equilibrada dio 110 y conservó al menos seis en cada mes completo.
  Ambas quedaron en 0 de 16 meses con las 15 aprobaciones exigidas.
- **2026-12-10, diagnóstico e implementación.** El contraste de precios
  XAUUSD de los informes muestra una hora de diferencia en RoboForex en
  tres semanas de marzo de 2025, la semana del 27 de octubre de 2025 y tres
  semanas de marzo de 2026. Convertir la apertura y el cierre de cada
  operación antes de ordenar los eventos y usar el mismo reloj para valorar
  en EUR. Repetir las simulaciones de las carteras guardadas con los
  informes alineados. La aceptación exige evidencia del reloj de campaña
  cuando la composición incluye estrategias de RoboForex.
- **2026-12-10, usuario e implementación.** Guardar avances en commits
  utilizables para poder continuar la fase 1 si se interrumpe el trabajo.
  `python -m tools.prop_v3_checkpoint` relee el inventario elegible del
  manager, comprueba los lotes de una cartera de V3 en la campaña completa
  y escribe un punto de continuación separado con el veredicto oficial.
  Requiere el mismo escenario de Hyper Growth y lee las fuentes de los
  agentes con el acceso de solo lectura habitual. El objetivo mensual se
  toma de la criba guardada. Ningún punto de continuación cuenta como
  resultado nuevo del laboratorio. El filtro de portafolios activos se
  resuelve con los usos del manager. `--proposals` continúa la búsqueda
  desde ese archivo. Prueba sustituciones con aperturas similares y
  ajustes de lote o integrantes para los meses con déficit, y guarda cada
  mejora al volver a medir con el simulador oficial. La siguiente ejecución
  usa una semilla nueva. La opción `--seed` reproduce la anterior.
  Este comando retoma el punto verificado en el equipo con Docker.

  ```powershell
  docker exec -e PYTHONPATH=/workspace/manager-repo --workdir /workspace/manager-repo mt5-autotester-manager python -u -m tools.prop_v3_checkpoint --runtime /app/runtime --checkpoint /app/runtime/prop_v3_relevo_intradia.json --output /app/runtime/prop_v3_relevo_intradia.json --proposals 360
  ```

  `runtime/prop_v3_piso_relevo_intradia.json` guarda la candidata equilibrada.
  Puede ocupar ambos argumentos de archivo y combinarse con
  `--preserve-monthly-minimum` para continuar conservando su mínimo mensual.
- **2026-12-10, verificación.** La mejor cartera experimental de V3
  reproducida con el inventario vigente obtuvo 130 aprobaciones, 24 fallos,
  mediana de cuatro días, cero rechazos y 139,90 € de margen libre mínimo.
  En meses completos sumó 125 aprobaciones, con un mínimo de cuatro y
  0 de 16 meses en meta. La cartera que maximiza el mínimo mensual alcanzó
  seis en cada mes completo y 112 en la campaña. Se conservaron por separado.
- **2026-12-10, verificación.** La reanudación sobre la cartera de 130
  comparó 2.489 composiciones distintas de 2.500 propuestas en 729,15
  segundos, después de preparar las fuentes. Conservó las aprobaciones,
  los fallos y los recuentos mensuales. El punto de continuación más tarde
  reprodujo las mismas cifras con 148,06 € de margen libre mínimo y cero
  rechazos, usando el inventario elegible del manager.
- **2026-12-10, implementación.** La reanudación dimensiona la caché de
  posiciones por las estrategias de partida. En una cartera de 152
  estrategias, 160 propuestas idénticas tardaron 55,78 y 58,09 segundos con
  128 entradas, frente a 44,34 y 43,62 con 304. Las cuatro pasadas eligieron
  la misma composición y reprodujeron el mismo resultado de fase 1.
- **2026-12-10, verificación.** La variante V3 que reservó plazas para
  carteras destacadas de cada mes obtuvo 84 aprobaciones y 38 fallos en
  105.200 propuestas y 2.403,79 segundos. La criba V3 de referencia obtuvo
  88 y 45 en 120.445 propuestas y 4.119,36 segundos. La mediana empeoró de
  cuatro a cinco días y el déficit mensual subió de 1.601 a 1.614 en la
  variante. Ambos resultados tuvieron cero rechazos por margen y 0 de 16
  meses en meta. Se conserva la búsqueda V3 de referencia.
- **2026-12-09, implementación.** Después del ajuste intradía de Hyper Growth,
  V3 prueba retirar miembros prescindibles y añadir lotes pequeños de
  estrategias útiles en los meses con menos aprobaciones. Conserva como
  candidata la composición previa y elige por el criterio mensual vigente
  tras repetir la campaña. Sobre las 3.003 estrategias, el ajuste pasó de 85
  a 88 aprobaciones y de 41 a 45 fallos. La mediana quedó en cuatro días,
  con cero rechazos, 0 de 16 meses en meta y 1.185 composiciones comparadas
  en 53,79 segundos. En la muestra controlada de 23 estrategias
  conservó las 57 aprobaciones de partida.
- **2026-12-09, diagnóstico.** En el inventario completo de 3.003 estrategias,
  V3 con la prueba del lote mínimo obtuvo 85 aprobaciones, mediana de cuatro
  días y 0 de 16 meses en meta. Ampliar desde el principio las propuestas de
  lotes produjo 79, mediana de seis días y 0 de 16. Se retiró esa variante
  de la búsqueda principal y se conservó la comprobación intradía del lote
  mínimo. Los dos resultados tuvieron cero rechazos por margen en la cartera
  final. El menor déficit mensual cuadrático fue 1.642 frente a 1.752.
- **2026-12-09, implementación.** Hyper Growth entrega a los motores las
  estrategias con lotes y datos intradía reproducibles. Si el máximo de
  margen estimado por día deja el lote mínimo fuera, V3 prueba una unidad
  sola y como complemento. La campaña intradía comprueba todas las
  aperturas y excluye las composiciones con rechazos o margen libre negativo.
- **2026-12-09, diagnóstico.** Usar el avance del saldo y los ciclos rápidos
  para seleccionar propuestas dio 107 aprobaciones en la campaña de fase 1.
  La reproducción del manager confirmó 103 en meses completos, una mediana
  de cuatro días y cero rechazos por margen. El mínimo se siguió evaluando
  por fecha real de aprobación en la campaña consecutiva y dio 0 de 16.
- **2026-12-09, diagnóstico.** La búsqueda local ampliada pasó de 85 a 105
  aprobaciones al rejugar la campaña completa con el inventario recargado,
  con cero rechazos por margen. Una cartera especializada llegó a 14 en
  marzo de 2026 y la candidata con mejor mínimo tuvo cinco en su peor mes.
  El veredicto de fase 1 sigue pendiente con 0 de 16 meses en meta. Los
  diagnósticos conservan la ventana, el presupuesto y las reglas de
  ejecución de la criba guardada.
- **2026-12-09, diagnóstico.** Una mejora aislada en un mes sólo se traslada
  al resultado si la misma cartera y sus lotes pasan las comprobaciones
  de toda la campaña. Julio tuvo 14 aprobaciones al buscar sólo ese mes,
  pero esa cartera tuvo 112 rechazos por margen en la ventana completa.
- **2026-12-09, implementación.** V3 interrumpe la simulación de una
  propuesta durante la selección de carteras si ya ha rechazado una apertura
  por margen o ha observado margen libre por debajo de la tolerancia vigente.
  Las propuestas viables recorren la campaña completa. Si más tarde hacen
  falta las cifras mensuales de una propuesta descartada, se reejecuta entera.
- **2026-12-09, implementación.** La simulación omite observaciones repetidas
  cuando el mismo instante no cambia posiciones ni saldo. Conserva todos los
  puntos de valoración al cambiar precios, cerrar o abrir posiciones.
- **2026-12-09, implementación.** La preparación intradía con caché vive
  en el motor común y conserva la misma campaña y orden de eventos.
- **2026-12-09, usuario.** Crear V3 y permitir editar el mínimo de
  aprobaciones por mes en la pantalla, con 15 por defecto.
- **2026-12-09, implementación.** V3 obtiene anclas de sus propias
  simulaciones mensuales y explora en cada ronda carteras con cobertura,
  rapidez y tasa de aprobación distintas. Cruza bloques de estrategias
  de esas carteras y puntúa cada propuesta con la campaña completa.
- **2026-12-09, implementación.** El encabezado de «Diseño de la prueba»
  identifica la última criba al terminar o al volver a abrir la pantalla.
- **2026-12-08, implementación.** V1 y V2 exploran incorporaciones y
  sustituciones para sus propios meses más flojos. Los indicios de PnL
  sólo ordenan qué propuestas probar. Cada propuesta se puntúa con la
  campaña intradía completa y sus comprobaciones de margen.
- **2026-12-08, usuario.** Las 15 aprobaciones son un mínimo exigible por mes
  completo y se deben cumplir simultáneamente todos los requisitos de fase 1.
  Terminar el cálculo y superar la fase tienen estados distintos.
- **2026-12-08, usuario.** La fase 1 necesita un mínimo de 15 aprobaciones
  mensuales. Aplicar el objetivo a V1 y V2, y mostrar cuántos meses completos
  llegan a la meta, la mediana mensual y el peor mes.
- **2026-12-08, implementación.** Ambos motores afinan los lotes de su propia
  cartera con ajustes locales. En esa pasada la campaña intradía decide si
  coinciden las posiciones y si hay margen suficiente. V2 da prioridad a
  complementos que aprobaron en los meses más flojos de la cartera en curso.
  V1 combina su recorrido por volumen con otro mensual, comparte entre
  ellos las simulaciones y elige por el objetivo mensual.
- **2026-12-08, usuario.** Mantener el 1:25 de la prueba que se está
  trabajando y comprobar los lotes que coinciden abiertos, con evidencia
  del margen en conjunto y contraste de fuentes.
- **2026-12-08, usuario.** V2 debe ser una búsqueda mejor e independiente de
  V1. Leer y actualizar estas reglas en cada trabajo de Experimenta Prop.
- **2026-12-08, implementación.** V2 inicia con evaluaciones propias y cruza
  sus anclas con el pool. Continúa con varias carteras, ajuste de lotes,
  sustituciones y reinicios propios. La recomposición conserva las
  estrategias obligatorias de la revisión y vuelve a calcular sus lotes.
- **2026-12-08, verificación.** La prueba controlada con cinco estrategias
  ejecutadas por separado obtuvo 17 aprobaciones con V1 y mediana de 2 días.
  V2 obtuvo 18 aprobaciones y mediana de 1 día. Esta prueba comprueba un caso
  conocido y deja pendiente la comparación con el pool real completo.
- **2026-12-08, comparación parcial.** En la primera muestra de ocho
  estrategias reales, ambos motores aprobaron 18 pruebas. V2 bajó la
  mediana de 17 a 16,5 días, con menos margen libre y mayor tiempo de
  cálculo. Los datos y las limitaciones están en
  [las notas de Experimenta Prop](prop_experiment.md).
- **2026-12-08, usuario.** Mostrar el motor activo en el selector durante
  el cálculo y retirar el rótulo «Motor de la próxima búsqueda».
- **2026-12-08, usuario.** La validación tick a tick corresponde a la fase 2
  y requiere un lanzamiento explícito. Construir y recomponer dejan esa
  validación pendiente. La cabecera identifica sus pasadas como «Portafolio
  Prop · Fase 2».
- **2026-12-08, diagnóstico.** La construcción iniciada a las 18:30 conservó
  `auto_continue=true` en los ajustes de la ejecución. Un guardado posterior
  dejó la casilla desmarcada, pero se usaron los ajustes de la ejecución al
  terminar la fase 1 y arrancó la validación en ICTrading a las 19:00.
- **2026-12-08, usuario.** «Detener» dejaba MT5 corriendo porque sólo cancelaba
  el seguimiento del manager. La fase 2 usa una ruta de ejecución inmediata
  que rechaza agentes ocupados y una ruta de parada por `check_id`. Si el
  agente ya cambió de trabajo, la orden deja ese nuevo trabajo intacto. En
  Windows el agente detiene el árbol del proceso de la comprobación, que
  incluye el MT5 del tester aunque se haya abierto sin consola.
