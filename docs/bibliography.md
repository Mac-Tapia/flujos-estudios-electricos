# Bibliografía — capa de decisión (`decision_layer`)

Referencias para fortalecer ML, CNN, GNN, evolutivos, generativos y MCDM
en planificación de redes (transmisión/distribución). Sin MADRL.

## Patrón canónico (literatura)

```text
Estudios PowerFactory → scores multicriterio
        → cribado de activos (loading / violaciones)
        → NSGA-II planes de refuerzo (cromosoma binario)
        → generativo: portafolios accionables
        → MCDM (TOPSIS / AHP / VIKOR / CRITIC)
        → ranking escenarios + propuestas de solución
```

Implementado: `pipeline_mode="nsga2_topsis"` + `solution_proposals` (refuerzos).

---

## Fundamentos

| Tema | Cita |
|------|------|
| NSGA-II | Deb, K.; Pratap, A.; Agarwal, S.; Meyarivan, T. (2002). *A Fast and Elitist Multiobjective Genetic Algorithm: NSGA-II*. IEEE Trans. Evolutionary Computation, 6(2), 182–197. https://doi.org/10.1109/4235.996017 |
| TOPSIS | Hwang, C. L.; Yoon, K. (1981). *Multiple Attribute Decision Making: Methods and Applications*. Springer. |
| AHP | Saaty, T. L. (1980). *The Analytic Hierarchy Process*. McGraw-Hill. |
| VIKOR | Opricovic, S.; Tzeng, G. H. (2004). *Compromise solution by MCDM methods*. European Journal of Operational Research. |
| CRITIC | Diakoulaki, D.; Mavrotas, G.; Papayannakis, L. (1995). *Determining objective weights in multiple criteria problems: The critic method*. Computers & Operations Research. |

---

## Revisiones TEP / MCDM en sistemas de potencia

1. Lumbreras, S.; Ramos, A. (2016). *The new challenges to transmission expansion planning. Survey of recent practice and literature review*. Electric Power Systems Research. https://doi.org/10.1016/j.epsr.2015.10.001
2. Hemmati, R.; Hooshmand, R. A.; Khodabakhshian, A. (2013). *State-of-the-art of transmission expansion planning: Comprehensive review*. Renewable and Sustainable Energy Reviews. https://doi.org/10.1016/j.rser.2013.03.015
3. Voropai, N. I.; Ivanova, E. Y. (2002). *Multi-criteria decision analysis techniques in electric power system expansion planning*. Electrical Power and Energy Systems. https://doi.org/10.1016/S0142-0615(01)00005-9

---

## NSGA-II + MCDM (híbridos)

4. Maghouli, P. et al. *Multi-Objective Value-Based Reliability Transmission Planning…* (NSGA-II + TOPSIS). IEEE. https://ieeexplore.ieee.org/document/5415732
5. Zhang, W. et al. (2020). *Data-driven configuration optimization… modified NSGA-II and CRITIC-TOPSIS*. Energy Conversion and Management. https://doi.org/10.1016/j.enconman.2020.112849
6. Hu, Y. et al. (2016). *An NSGA-II based multi-objective optimization for combined gas and electricity network expansion planning*. Applied Energy. https://doi.org/10.1016/j.apenergy.2015.10.148
7. MDPI Energies (2024). *AHP to select final solution after NSGA-II* (híbridos + almacenamiento). https://www.mdpi.com/1996-1073/17/24/6435
8. VDS-NSGA-II + **VIKOR** para GEP+TEP multiyear. https://cris.unibo.it/handle/11585/938156
9. Maghouli / TEP multiobjetivo con N-1 + NSGA-II. https://ieeexplore.ieee.org/document/6625135

---

## Tesis (maestría / doctorado)

10. Ramirez-Rosado, I. J. / Brunel — *A genetic algorithm for power distribution system planning*. https://bura.brunel.ac.uk/handle/2438/7891
11. Brunel — *Optimal Distributed Generation* (NSGA-II + MATPOWER). https://bura.brunel.ac.uk/bitstream/2438/11483/1/FulltextThesis.pdf
12. FEUP (Porto, 2018) — *Planeamento de redes de distribuição com incerteza na produção distribuída* (NSGA-II + Monte Carlo). https://hdl.handle.net/10216/113531
13. UFPR — *Planejamento multiestágio… confiabilidade e GD* (NSGA-II + Monte Carlo). https://acervodigital.ufpr.br/xmlui/handle/1884/56589
14. Universidad de Cuenca (2021) — *Planeamiento de la expansión del sistema de transmisión… NSGA-II* (Garver 6 nodos). https://dspace.ucuenca.edu.ec/items/f5ed1357-5fda-432c-8d7f-41a7b24f5be3
15. UiTM — *Steady state security analysis using artificial neural network* (contingency ranking). https://ir.uitm.edu.my/id/eprint/125637/1/125637.pdf

---

## GNN / topología

16. GraPhyR — *Physics-Informed Graph Neural Network for Dynamic Reconfiguration*. https://arxiv.org/html/2310.00728
17. Yu et al. — *Reconfigure Distribution Network with Physics-Informed GNN* (119-bus). https://intra.ece.ucr.edu/~nyu/papers/2023-Reconfig-GNN.pdf
18. Frontiers (2025) — *Dynamic reconfiguration… GNN-guided Branch & Bound*. https://www.frontiersin.org/articles/10.3389/fenrg.2025.1712652
19. IEEE — *Application of Graph Neural Network in Topology Optimization of Distribution Network*. https://ieeexplore.ieee.org/document/10693044

---

## CNN / ML para seguridad y ranking

20. Deep CNN for *N-1 contingency screening* (ACPF como imagen). NSF PAR: https://par.nsf.gov/servlets/purl/10107959
21. Deep CNN + DFS cascading outage screening. https://par.nsf.gov/biblio/10167231
22. ICNN for *N-k contingency screening*. PMLR: https://proceedings.mlr.press/v283/christianson25a.html
23. Ebadi et al. (2024). *Multi-Criteria Decision Making in Optimal Operation… Unbalanced Distribution Networks*. IEEE Access.

---

## Python ↔ DIgSILENT PowerFactory

24. *Solving ORPD through a Python–DIgSILENT Interface* (pymoo / GA). https://doi.org/10.3390/computation10080128
25. *Combined Use of Python and DIgSILENT PowerFactory… Variable Renewable Generation*. https://www.mdpi.com/2079-9292/13/11/2134
26. DIgSILENT — Network Planning overview. https://faq.digsilent.de/en/paper-reader-pf-en/network-planning-it-s-about-more-than-just-analysis.html

---

## Modelos adicionales (roadmap)

| Modelo | Rol | Prioridad en `flujos` |
|--------|-----|------------------------|
| AHP / FAHP | Pesos por juicio experto | Implementado (`weight_method="ahp"`) |
| CRITIC | Pesos objetivos desde datos | Implementado (`weight_method="critic"`) |
| VIKOR | Compromiso post-Pareto | Implementado (`mcdm_method="vikor"`) |
| PROMETHEE / ELECTRE | Outranking | Pendiente |
| SPEA2 / MOEA/D / MOPSO | Alternativas a NSGA-II | Pendiente |
| Physics-informed GNN | Topología real del bridge | Pendiente |
| pymoo | NSGA-II académico estándar | Pendiente (opcional) |
| Monte Carlo escenarios | Incertidumbre carga/GD | Pendiente |
| Planes de refuerzo accionables | Cribado + NSGA-II binario + muestreo | **Implementado** (`proposals`, `run_plan_search`, `generate_reinforcement_proposals`) |

---

## Propuestas accionables (revisión ~2015–2025, ES / PT / EN)

Patrón convergente en tesis y artículos:

```text
Diagnóstico (loading / violaciones)
  → cribado de candidatos (espacio reducido)
  → cromosoma binario de intervenciones (NSGA-II)
  → frente Pareto (inversión vs residual / confiabilidad)
  → MCDM (TOPSIS / fuzzy / AHP) → plan compromiso
```

### Portugués (tesis)

27. UFPR — *Planejamento multiestágio… confiabilidade e GD* (NSGA-II + Monte Carlo; individuos = componentes del plan). https://acervodigital.ufpr.br/xmlui/handle/1884/56589
28. UNESP — *Planejamento da expansão de curto prazo… GD e confiabilidade* (NSGA-II; reconductorado, capacitores, protección). https://repositorio.unesp.br/entities/publication/bebd8ee6-80ae-40c6-b9ff-21e28cc2c258
29. UNIOESTE — *Modelos de otimização… índices de confiabilidade* (NSGA-II; inversión vs DEC/FEC/CENS). https://tede.unioeste.br/handle/tede/1082

### Español (artículos / tesis)

30. SciELO Colombia (2023) — *Multi-objective reconfiguration… NSGA-II and local improvement* (branch-exchange + mejora local). http://www.scielo.org.co/scielo.php?script=sci_arttext&pid=S0012-73532023000500089
31. SciELO Chile (2022) — *Reconfiguración multiobjetivo… NSGA-II + GD*. https://www.scielo.cl/scielo.php?script=sci_arttext&pid=S0718-33052022000300592
32. UNAL Colombia — *Esquema de planificación de expansión… generación distribuida*. https://repositorio.unal.edu.co/items/e961544a-4d53-4fca-aa25-535ff96388e2
33. Universidad de Cuenca (2021) — PET + NSGA-II + emisiones (Garver). https://dspace.ucuenca.edu.ec/items/f5ed1357-5fda-432c-8d7f-41a7b24f5be3

### English (journals / conference)

34. MDPI Processes (2019) — *Optimal Siting and Sizing of DG Based on Improved NSGA-II*. https://www.mdpi.com/2227-9717/7/12/955
35. MDPI Energies (2023) — *Multi-Period Transmission Expansion Planning… NSGA-II*. https://doi.org/10.3390/en16052170
36. Archives of Electrical Engineering — *Fuzzy ranking based NSGA-II for network overload alleviation*. https://journals.pan.pl/Content/84963/PDF/04_paper.pdf
37. MDPI Energies (2021) — *TNEP considering wind/load uncertainties… Multi-Agent DDQN* (líneas candidatas; fuera de alcance MADRL en este repo, pero motiva cribado de candidatos). https://www.mdpi.com/1996-1073/14/19/6073
38. ESREL 2024 — *TEP via Multi-Objective Deep RL* (expansión de capacidad en ramas candidatas). https://esrel2024.com/wp-content/uploads/articles/ea1/transmission-expansion-planning-via-multi-objective-deep-reinforcement-learning.pdf

### Mapeo a `flujos`

| Paso literatura | Módulo |
|-----------------|--------|
| Cribado loading / violaciones | `studies/network_planning.py` + `decision_layer/proposals.py` |
| Muestreo de portafolios | `generative.generate_reinforcement_proposals` |
| NSGA-II binario + mejora local | `evolutionary.run_plan_search` |
| Ranking / compromiso | `mcdm` (TOPSIS/VIKOR) + `solution_proposals` en orquestador |
| Límites normativos PE + IEEE/IEC | `config/norms.yaml` + `flujos.norms` (COES PR-08/PR-20) |
| Trazado / vías (Earth + mapa) | `flujos.geo` (KML + HTML OSM + URL Google Earth) |
| Dibujo en DigSILENT | `bridge/digsilent_drawing.py` (IntVariation + anotaciones) |

---

## Normativa peruana e internacional (límites operativos)

39. COES PR-08 — *Criterios de Seguridad Operativa de Corto Plazo para el SEIN* (OSINERGMIN Res. 18-2026-OS/CD; El Peruano). Normal ±7% Vop; N-1 +7,5/−10% (≥200 kV) y ±10% (100–200 kV); sobrecarga excepcional líneas +35%, TR +5%.
40. COES PR-20 — *Ingreso, Modificación y Retiros de Instalaciones del SEIN* (EPO/EO; Res. 173-2024-OS/CD).
41. Reglamento de Transmisión — DS 027-2007-EM.
42. IEEE/IEC planning practice — banda intacta 0.95–1.05 pu; rating térmico normal pre-contingencia (perfil `ieee_iec_planning` en `norms.yaml`).

---

## Confiabilidad, estabilidad de tensión y siting SE

43. Billinton, R.; Allan, R. N. — *Reliability Evaluation of Power Systems* (enumeración de estados, λ/μ, ENS/SAIDI/SAIFI). Módulo: `studies/reliability_compositions.py`.
44. Kundur, P. — *Power System Stability and Control* (McGraw-Hill). Curvas PV, margen de carga al colapso. Módulo: `studies/voltage_stability.py`.
45. Taylor, C. W. — *Power System Voltage Stability* (McGraw-Hill). Punto de colapso / QV. Módulo: `studies/voltage_stability.py`.
46. Voronoi + densidad de carga para ubicación de SE de distribución (Lloyd ponderado). Módulo: `studies/substation_siting.py`.
47. Transferencia de carga entre alimentadores (tie-open / seccionamiento; anillo → radial). DigSILENT: ElmFeeder, ElmCoup, ComTieopt. Módulo: `studies/load_transfer.py`.
48. Evaluación de nueva carga / PIDE (refuerzo, ampliación, mejoramiento) por año. Módulos: `bridge/data_import.import_connection_requests`, `studies/connection_assessment.py`, `decision_layer/pide.py`.

---

## Actualización 2024–2026 — nuevas referencias por área

Búsqueda dirigida (2016–2026, con foco 2020–2026) para reforzar las cuatro áreas de investigación aplicada del proyecto. Todas las referencias fueron verificadas por búsqueda web real con URL accesible — ninguna fue inventada. Se marcan explícitamente los casos donde la autoría o el método exacto no pudieron confirmarse con certeza total; esos ítems deben revisarse manualmente antes de citarlos en un documento formal de tesis.

### GNN / ML physics-informed (OPF, contingencias, surrogate)

Refuerza el bloque señalado en `docs/research.md` como "Media–baja (extensible)… GNN physics-informed pendiente" y los módulos heurísticos `decision_layer/gnn/`, `decision_layer/cnn/`, `decision_layer/ml/` (fallback NumPy sin backend torch real).

49. Varbella, A.; Briens, D.; Gjorgiev, B.; D'Inverno, G. A.; Donti, P. L.; Sansavini, G. (2024). *PINCO: Physics-Informed Graph Neural Networks for Robust AC-Optimal Power Flow*. arXiv:2410.04818. (inglés — Suiza/EEUU: ETH Zürich, MIT). https://arxiv.org/abs/2410.04818
50. López-García, T. B.; Domínguez-Navarro, J. A. (2024). *Optimal Power Flow With Physics-Informed Typed Graph Neural Networks*. IEEE Trans. Power Systems, 40(1), 381–393. (español/inglés — España, Universidad de Zaragoza). https://zaguan.unizar.es/record/148610
51. Pham, T.; Li, X. (2024). *N-1 Reduced Optimal Power Flow Using Augmented Hierarchical Graph Neural Network*. arXiv:2402.06226. (inglés — EEUU, Univ. Houston). https://arxiv.org/abs/2402.06226
52. Ngo, Q.-H.; Nguyen, B. L. H.; Vu, T. V.; Zhang, J.; Ngo, T. (2024). *Physics-informed Graphical Neural Network for Power System State Estimation*. Applied Energy, 358, 122602 (arXiv:2312.17738). (inglés — EEUU). https://arxiv.org/abs/2312.17738
53. Nakiganda, A. M.; Chatzivasileiadis, S. (2023). *Graph Neural Networks for Fast Contingency Analysis of Power Systems*. arXiv:2310.04213. (inglés — Dinamarca, DTU). https://arxiv.org/abs/2310.04213
54. *Graph Neural Network Framework for Security Assessment Informed by Topological Measures*. arXiv:2301.12988. (inglés). https://arxiv.org/pdf/2301.12988
55. *SafePowerGraph: Safety-aware Evaluation of Graph Neural Networks for Transmission Power Grids*. arXiv:2407.12421. (inglés). https://arxiv.org/html/2407.12421v1
56. Saur, A. (2024). *Graph Neural Networks for Electrical Grid State Estimation*. Tesis de maestría, Universität Freiburg. (alemán/inglés — Alemania). https://ad-publications.cs.uni-freiburg.de/theses/Master_Armin_Saur_2024.pdf
57. Priyadi, I.; Sudiarto, B.; Ramli, K.; Halim, A.; Daratha, N.; Husnayain, F.; Gunawan, T. S.; Abu Hanifah, M. S. (2025). *Enhancing Power System Security Through Deep CNN-Based N-1 and N-2 Contingency Screening: Application in Indonesia's Java-Madura-Bali Grid Network*. International Review of Electrical Engineering (IREE), 20(3), 187–202. (inglés — Indonesia). https://www.praiseworthyprize.org/jsm/index.php?journal=iree&page=article&op=view&path[]=29116
58. *Contingency Analysis in Power System*. Tesis de maestría (Power Systems & Electric Drives), Thapar University, Patiala. (inglés — India; ranking de contingencias con red neuronal RBF). https://www.researchgate.net/publication/264555752
59. Yagoubi, M.; Bederina, H. (2023). *Surrogate-Assisted NSGA-II Algorithm for Expensive Multiobjective Optimization*. GECCO 2023 Companion, Lisboa. (inglés — Francia). https://hal.science/hal-04096875

> Aplica a `decision_layer/gnn/__init__.py` (message-passing physics-informed en vez de embedding sintético: #49–52, #56), a `decision_layer/cnn/__init__.py` (#57–58) y a `decision_layer/ml/__init__.py` + `evolutionary.run_plan_search` como surrogate de fitness (#59). No se encontraron tesis GNN/CNN de sistemas de potencia verificables en portugués o chino dentro del alcance de esta búsqueda.
>
> **Trazabilidad de implementación (2026-08, bloque PINN/GNN)**: se implementó y validó el componente físico correspondiente a #49–52 en `decision_layer/gnn/__init__.py` — `power_flow_residual`/`physics_loss` (ecuaciones AC en forma polar, Kundur #44) y `ybus_from_lines`. Las ecuaciones se contrastan por **dos vías matemáticamente independientes** (forma polar G/B y fasores complejos `S=V·conj(YV)`) en `tests/unit/test_gnn_physics.py`. La extracción de topología ahora conserva atributo y unidad reportados por PowerFactory, calcula cobertura y declara `complete`/`partial`; no interpreta R/X como pu por su nombre ni imputa valores ausentes. `surrogate.py` implementa propagación sobre el grafo, split reproducible por Study Case, readout ridge multi-salida, métricas y un gate que rechaza procedencia o cobertura insuficiente. `scripts/capture_train_gnn_surrogate.py` deja preparada la captura real sobre `MV Distribution Network` con `allow_command_creation=False`. PowerFactory (`ComLdf`) sigue siendo la fuente de verdad; el artefacto entrenado solo sirve para screening y requiere reevaluación. **Pendiente externo**: liberar la sesión/licencia de PowerFactory, capturar suficientes escenarios reales y someter el modelo resultante a revisión técnica; no se declaran pesos reales mientras ese artefacto no exista.

### MCDM + NSGA-II — literatura reciente (2022–2026)

Refuerza `decision_layer/mcdm/__init__.py`, `decision_layer/evolutionary/__init__.py` y `decision_layer/proposals.py`.

60. Ma, H.; Zhang, Y.; Sun, S.; Liu, T.; Shan, Y. (2023). *A comprehensive survey on NSGA-II for multi-objective optimization and applications*. Artificial Intelligence Review, 56, 15217–15270. (inglés). https://doi.org/10.1007/s10462-023-10526-z
61. Leng, Y.-J.; Li, X.-S.; Zhang, H. (2024). *NSGA-T: A novel evaluation method for renewable energy plans*. Energy, 290, 130174. (inglés — China). https://doi.org/10.1016/j.energy.2023.130174
62. Zhu, W.; Han, J.; Ge, Y.; Yang, J.; Liang, W. (2024). *Multi-criteria optimization of a combined power and freshwater system using modified NSGA-II and AHP-entropy-topsis*. Renewable Energy, 227. (inglés — China, Shandong University). https://www.sciencedirect.com/science/article/abs/pii/S0960148124005573
63. Lu, Z.; Gao, Y.; Xu, C.; Li, Y. (2023). *Configuration optimization of an off-grid multi-energy microgrid based on modified NSGA-II and order relation-TODIM*. Journal of Cleaner Production, 383, 135312. (inglés — China). https://doi.org/10.1016/j.jclepro.2022.135312
64. MDPI Sustainability (2026). *An Improved NSGA-II–TOPSIS Integrated Framework for Multi-Objective Optimization of Electric Vehicle Charging Station Siting*. 18(2), 668. (inglés). https://www.mdpi.com/2071-1050/18/2/668
65. Abdul, D.; Wenqi, J.; Tanveer, A. (2022). *Prioritization of renewable energy source for electricity generation through AHP-VIKOR integrated methodology*. Renewable Energy, 184, 1018–1032. (inglés). https://www.sciencedirect.com/science/article/abs/pii/S0960148121015081
66. Sankar, M. M.; Chatterjee, K. (2023). *A posteriori multiobjective techno-economic accommodation of DGs in distribution network using Pareto optimality and TOPSIS approach*. Journal of Ambient Intelligence and Humanized Computing, 14, 4099–4114. (inglés). https://doi.org/10.1007/s12652-022-04473-w
67. Huanca, D. H.; Falcão, D. M.; Bento, M. E. C. (2024). *Transmission Expansion Planning Considering Storage, Flexible AC Transmission System, Losses, and Contingencies to Integrate Wind Power*. Energies, 17(7), 1777. (inglés — Brasil, COPPE/UFRJ). https://doi.org/10.3390/en17071777
68. Rizzo, F. (2018/19). *Ottimizzazione delle reti di distribuzione*. Tesis de laurea magistrale, Politecnico di Torino. (italiano — Italia; enfoque Pareto confirmado, **uso de NSGA-II específicamente sin confirmar** — verificar antes de citar). https://webthesis.biblio.polito.it/8649/1/tesi.pdf

> Aplica a `mcdm/__init__.py` (`resolve_weights`, `topsis`, `vikor`, `ahp_weights`, `entropy_weights`: #61–63, #65), a `evolutionary/__init__.py` (`run_evolutionary_search`, `run_plan_search`: #60, #64) y a `proposals.py`/`studies/network_planning.py` (#66–67).

### Confiabilidad, estabilidad de tensión, siting y reconfiguración — refuerzo internacional

Refuerza `studies/reliability_compositions.py`, `studies/voltage_stability.py`, `studies/substation_siting.py` y `studies/load_transfer.py`, más allá de los clásicos Billinton/Allan y Kundur/Taylor (#43–45).

69. Bhargava, C.; Pilly, G. (2023). *Reliability evaluation of radial distribution system considering common mode failures and different weather effects*. Energy Reports. (inglés — India). https://www.sciencedirect.com/science/article/pii/S2772671123002899
70. Guimarães, I. O.; Leite da Silva, A. M.; Nascimento, L. C.; Fotuhi-Firuzabad, M. (2024). *Reliability assessment of distribution grids with DG via quasi-sequential Monte Carlo simulation*. Electric Power Systems Research. (inglés — Brasil). https://www.sciencedirect.com/science/article/abs/pii/S0378779624000117
71. MDPI Applied Sciences (2025). *Enhancing Reliability Performance in Distribution Networks Using Monte Carlo Simulation for Optimal Investment Option Selection*. 15(8), 4209. (inglés). https://doi.org/10.3390/app15084209
72. IEEE (2018). *Distribution network reliability enhancement through reliability based methodology: A case study in Soweto Eskom distribution*. (inglés — Sudáfrica). https://ieeexplore.ieee.org/document/8282488
73. Valuva, C.; Chinnamuthu, S.; Khurshaid, T.; Kim, K.-C. (2023). *A Comprehensive Review on the Modelling and Significance of Stability Indices in Power System Instability Problems*. Energies, 16(18), 6718. (inglés). https://www.mdpi.com/1996-1073/16/18/6718
74. MDPI Energies (2021). *Comprehensive Review of Short-Term Voltage Stability Evaluation Methods in Modern Power Systems*. 14(14), 4076. (inglés). https://www.mdpi.com/1996-1073/14/14/4076
75. UNAM, Instituto de Ingeniería (2014). *Estabilidad de voltaje en redes eléctricas*. Tesis. (español — México; **autoría no confirmable** en el texto extraído; jurado incluye Maya Ortiz, Fuerte Esquivel, Ángeles Camacho — verificar portada antes de citar). https://tesiunamdocumentos.dgb.unam.mx/ptd2014/noviembre/0721874/0721874.pdf
76. FPUNE, Maestría en Ingeniería Eléctrica. *Utilización de las curvas PV y QV como herramienta de análisis de estabilidad de tensión*. Tesis. (español — Paraguay; **autoría solo inferida del nombre de archivo, no verificada en portada** — usar con cautela). https://www.fpune.edu.py/v2/assets/docs/Maestria/Electrica/ClaudioSaldivar.pdf
77. Bosisio, A.; Berizzi, A.; Merlo, M.; Morotti, A.; Iannarelli, G. (2022). *A GIS-Based Approach for Primary Substations Siting and Timing Based on Voronoi Diagram and Particle Swarm Optimization Method*. Applied Sciences, 12(6), 6008. (inglés — Italia). https://doi.org/10.3390/app12126008
78. Shabbiruddin; Sherpa, K. S.; Chakravorty, S.; Ray, A. (2016). *Power Substation Location Selection and Optimum Feeder Routing using GIS: A Case Study from Bihar (India)*. Indian Journal of Science and Technology. (inglés — India). https://indjst.org/articles/power-substation-location-selection-and-optimumfeeder-routing-using-gis-a-case-studyfrom-bihar-india
79. Prompook, T.; Jittanon, S.; Phumeesut, K.; Termritthikun, C.; et al. (2025). *Impact of distance measures in adaptive K-means clustering on load profiles and spatial patterns of distributed substations in Thailand*. Scientific Reports. (inglés — Tailandia). https://www.nature.com/articles/s41598-025-07475-8
80. International Journal of Low-Carbon Technologies (2024). *Urban distribution network planning and zoning design based on improved K-means clustering in low carbon background*. Oxford Academic. (inglés — China). https://academic.oup.com/ijlct/article/doi/10.1093/ijlct/ctae140/7762006
81. Tibaduiza Rincón, E. E. (2020). *Reconfiguración óptima de redes de distribución considerando la reducción de pérdidas técnicas y el mejoramiento de la confiabilidad*. Tesis de maestría, Universidad Industrial de Santander. (español — Colombia). https://noesis.uis.edu.co/items/26690b28-84be-4e1e-93b9-0b1c12e57e77
82. Lotfi, H.; Hajiabadi, M. E.; Parsadust, H. (2024). *Power Distribution Network Reconfiguration Techniques: A Thorough Review*. Sustainability, 16(23), 10307. (inglés). https://www.mdpi.com/2071-1050/16/23/10307
83. Bhugwandeen, R.; Saha, A. *Improving Reliability on Distribution Systems by Network Reconfiguration*. Tesis, University of KwaZulu-Natal. (inglés — Sudáfrica). https://researchspace.ukzn.ac.za/server/api/core/bitstreams/9e79a172-e6a1-4fdb-aa60-e6d22e9d3c04/content
84. SciELO Perú (2024). *Reconfiguración de redes eléctricas de distribución mediante el algoritmo de recocido simulado*. (español — Perú). http://www.scielo.org.pe/scielo.php?script=sci_arttext&pid=S2309-04132024000100051

> Aplica a `reliability_compositions.py` (#69–72), `voltage_stability.py` (#73–76, con las salvedades de autoría anotadas; `run_pv_collapse` validado contra el punto de nariz analítico de un sistema de 2 barras — ver test_voltage_stability_pv.py, coincide dentro de ~1.5 pasos de d_lambda con la solución cerrada de la cuadrática V2²), `substation_siting.py` (#77–80, implementado: refinamiento PSO opt-in `pso_refine` en `_pso_refine_seeds`, Bosisio et al. #77) y `load_transfer.py` (#81–84, con salvedad: #84 recocido simulado no se implementó porque el problema que resuelve este módulo — 1 tie + 1 seccionador — ya está cubierto por búsqueda exhaustiva barata; SA aplicaría a una futura reconfiguración multi-switch de red completa, fuera del alcance actual).
>
> **Hallazgo `plini` vs `scale` — CERRADO (2026-08-07)**. Detectado al construir el bridge sintético para validar `run_pv_collapse`: la lectura `pf_attr(load, "plini", "m:P:bus1", "P")` devolvía el setpoint nominal antes que el resultado de flujo, ignorando el escalado `scale`/`scale0`.
>
> *Resolución*: la semántica es la documentada por DIgSILENT (TechRef *General Load*): **P = scale · P0** con P0 = `plini`, y el mismo factor aplica a Q0 = `qlini`; el resultado post-flujo `m:P` ya incorpora el factor. No hizo falta una instalación de PowerFactory para decidirlo: el orden correcto (medido → `setpoint·scale`) es el que el propio paquete ya aplicaba en `_helpers.load_active_power_mw`, consumido por `reliability_compositions.py` y `voltage_stability.py`. El error era de **consistencia interna**, no de semántica desconocida.
>
> *Cambios*: `_helpers.py` centraliza los nombres de atributo (`P_MEASURED_ATTRS`/`P_SETPOINT_ATTRS`/`Q_*`) y expone `load_scale_factor`, `load_effective_pq` y `load_active_power_mw`. Se migraron los dos sitios que quedaban fuera:
> - `substation_siting.py::_loads_from_pf` — el peso de densidad w_i = P_i usaba `plini` crudo. Efecto real: con `scale`≠1 el centroide ponderado de Lloyd/PSO se sesgaba, y —peor que lo anotado originalmente— el setpoint tenía precedencia sobre `m:P`, de modo que el siting **descartaba el resultado del flujo aun cuando existía**.
> - `demand.py::collect_load_records` — `p_mw`/`q_mvar` (y por tanto `p_total_mw`) mezclaban MW medidos con setpoint sin escalar, lo que podía hacer que `demand.p_total_mw` y `voltage_stability.p_base_mw` discreparan para el mismo modelo. Ahora `p_mw`/`q_mvar` son efectivos, `p_set_mw`/`q_set_mvar` siguen siendo el nominal y se añade el campo `scale`.
>
> *Validación*: `tests/unit/test_load_power_scaling.py` (11 casos) fija las dos ramas —resultado medido y `setpoint·scale`—, el signo, el default `scale=1.0`, y la coincidencia `demand.p_total_mw == _helpers.system_load_mw`. Se verificó que los casos de siting y demanda fallan con el código anterior (5.0 vs 10.0 sin flujo; 5.0 vs 6.0 con flujo; 10.0 vs 10.5 en demanda). **Pendiente para el usuario, no bloqueante**: confirmar contra un proyecto PowerFactory real que las cargas del modelo usan `scale` (y no una característica `pcharac`/Operation Scenario) como mecanismo de escalado — si el escalado vive en una característica, `m:P` post-LDF lo captura igual, pero la rama de fallback devolvería el nominal.
>
> **Trazabilidad de implementación (#69–72 → `run_monte_carlo_reliability`)**: al implementar la simulación Monte Carlo secuencial en `studies/reliability_compositions.py`, se intentó leer el texto completo de estas 4 fuentes (ScienceDirect, MDPI) y todas devolvieron HTTP 403 (paywall/bloqueo de bots) — igual que había ocurrido en la búsqueda inicial. Se buscaron fuentes abiertas equivalentes (ver commit del código): se confirmó por múltiples resultados de búsqueda independientes que (a) el coeficiente de variación beta=σ/(μ√N) con beta<5% es el criterio de convergencia estándar en esta literatura, y (b) SAIFI/SAIDI/ENS/CAIDI son las métricas de salida estándar (IEEE 1366). El algoritmo de renovación alternante por componente (TTF~Exp(λ), TTR~Exp(1/MTTR)) implementado es el método Monte Carlo secuencial clásico de Billinton & Allan (#43) — no una reproducción exacta del método "cuasi-secuencial" específico de #70 (que además modela GD y switching, no implementado aquí). Esta salvedad queda documentada en el docstring de `run_monte_carlo_reliability`.

### PIDE/PIT y marcos regulatorios comparados (Perú y Latinoamérica)

Refuerza `decision_layer/pide.py`, `decision_layer/pit.py`, `decision_layer/investment_plans.py` y `studies/connection_assessment.py`. **Nota honesta**: no existe literatura académica indexada hiperespecífica sobre "clasificación PIDE/PIT" como constructo — es un vacío real; se priorizó normativa oficial verificable más literatura de planificación regulada comparable.

85. Osinergmin (vigente desde Res. 112-2024-OS/CD, modif. Res. 149-2024-OS/CD; metodología base Res. 217-2013-OS/CD). *Plan de Inversiones de Transmisión (PIT)*. (español — Perú, normativa oficial). https://www.osinergmin.gob.pe/empresas/electricidad/transmision/plan-inversiones
86. Universidad Nacional de Ingeniería, tesis (2018). *Modelo multietapa para el planeamiento óptimo de la expansión de redes de subtransmisión considerando reconfiguración y pérdidas técnicas: caso Lima Sur*. (español — Perú; autoría por confirmar en el registro original). https://www.researchgate.net/publication/326786334
87. Osinergmin. *La Industria de la Electricidad en el Perú: 25 años de aporte al desarrollo del país*. (español — Perú, libro institucional). https://www.osinergmin.gob.pe/seccion/centro_documental/Institucional/Estudios_Economicos/Libros/Osinergmin-Industria-Electricidad-Peru-25anios.pdf
88. Unidad de Planeación Minero Energética – UPME (2024). *Plan de Expansión de Transmisión 2025–2039*. (español — Colombia, normativa oficial). https://www.minenergia.gov.co/documents/15877/Plan-Expansion-Transmision-2025-2039.pdf
89. Altamirano, D.; Samper, M.; García Santander, L.; Quiroz, D.; Salazar, E.; Jurado, M.; Oro, M.; Rodríguez, L.; Roa, C. (2023). *Oportunidades y desafíos en la planificación de la transmisión zonal de Chile considerando particularidades del sistema de distribución*. Ingeniare. Revista Chilena de Ingeniería, 31(1). (español — Chile). https://www.scielo.cl/scielo.php?script=sci_arttext&pid=S0718-33052023000100205
90. de Carvalho, R. N. F.; Rego, E. E.; Sangy, P. E. R.; Brandão, S. Q. (2024). *A Crisis-Proof Electrical Power System: Desirable Characteristics and Investment Decision Support Approaches*. Electricity (MDPI), 6(4), art. 61. (inglés — Brasil). https://doi.org/10.3390/electricity6040061
91. Guerrero, D.; Rosellón, J. (2018). *Planeación óptima de la red de transmisión eléctrica de Baja California Sur*. Investigación Económica, 77(305). (español — México). https://www.scielo.org.mx/scielo.php?script=sci_arttext&pid=S0185-16672018000300121
92. Zhao, W.; Liu, Z.; Zhang, R.; Lu, M.; Zhao, W. (2025). *Optimisation Study of Investment Decision-Making in Distribution Networks of New Power Systems—Based on a Three-Level Decision-Making Model*. Energies, 18(13), 3497. (inglés — China). https://doi.org/10.3390/en18133497
93. Zhou, M.; Chen, Y.; Zhou, L.; Zhan, J.; Chong, H.-Y. (2025). *Strengthening power grid projects' governance and sustainability through lifecycle auditing*. Scientific Reports, 15. (inglés — China). https://www.nature.com/articles/s41598-025-20389-9
94. Monaco, R.; Leiva Vilaplana, J. A.; Bergaentzlé, C.; Nielsen, P. S.; Ackom, E.; Zerriffi, H. (2024). *Regulatory Levers and Investment Decisions in Power Grid Digitalization: A System Dynamic Approach*. DTU Research Database. (inglés — Dinamarca). https://orbit.dtu.dk/en/publications/regulatory-levers-and-investment-decisions-in-power-grid-digitali/

> Aplica a `pit.py` (#85, #87), `investment_plans.py` (#85–94 como contexto comparado), `pide.py` (#92, #94) y `connection_assessment.py` (evaluación de nueva carga por año, ligado a #85–86).
>
> **Alcance de la implementación en este bloque (2026-08-07) — deliberadamente sin algoritmo**: se mantiene la decisión de **no** implementar aquí un método de la literatura. La tipología ampliación/refuerzo/mejoramiento (PIDE) y elemento/naturaleza (PIT) es una clasificación **normativa**, no un problema de optimización; trasplantar el modelo de scoring de tres niveles de Zhao et al. (#92) sin criterios peruanos verificados produciría números con apariencia de rigor y ningún respaldo. Las referencias #85–94 quedan como contexto comparado.
>
> Lo que sí se corrigió son **defectos de código verificables sin literatura** (cableado de datos, no criterios):
> - `pide.py::enrich_candidates_with_pide` nunca poblaba `reliability_issue`, parámetro que `classify_pide` declara desde el inicio: **ningún candidato podía clasificarse por confiabilidad**. El dato ya existía — `proposals.extract_reinforcement_candidates` deja el origen del candidato en `studies`. Se conecta desde ahí, sin tocar el orden de precedencia de criterios ya autorado (la sobrecarga térmica sigue ganando).
> - `needs_new_branch` usaba conjuntos distintos por dominio: `{extension, new_feeder}` en PIDE vs `{extension, new_feeder, new_line}` en PIT, de modo que un candidato `new_line` era expansión en transmisión y mejoramiento residual en distribución. Unificado en `pide.NEW_BRANCH_ACTIONS`, consumido por ambos módulos.
> - Default contradictorio: `enrich_candidates_with_pide(is_new_connection=True)` frente a `enrich_candidates_for_plans(is_new_connection=False)` — el mismo catálogo se clasificaba distinto según la puerta de entrada. Unificado en `False`; `connection_assessment.py` lo pasa `True` explícitamente, que es su contexto real.
>
> *Validación*: `tests/unit/test_pide_pit_wiring.py` (8 casos). Se comprobó que los cuatro casos discriminantes fallan con la lógica anterior (reliability→`ampliacion` en vez de `mejoramiento`; `new_line`→`mejoramiento` en vez de `ampliacion`; catálogo con 92 % de carga→`ampliacion` en vez de `refuerzo`).
