# Scouting Liga VIPS · Villalba Gilmar

Web privada de scouting de la Liga VIPS Masculina (FBM, Grupo Impar) para el cuerpo técnico de Villalba Gilmar: clasificación con estadísticas avanzadas, ficha de cada equipo y jugador, plan de partido contra cada rival, análisis de cada partido, calendario e informes PDF descargables.

## Cómo está hecha

```
public/index.html        La web (una sola página). No contiene datos.
api/login.js             Comprueba usuario y contraseña y guarda una cookie de sesión firmada.
api/data.js              Entrega los datos de la liga solo si hay sesión iniciada.
api/logout.js            Cierra la sesión.
data/liga.json           Datos de la liga (los genera el script). No se publica como archivo.
data/calendario.csv      Las 22 jornadas con la fecha real de cada partido.
data/plantillas.csv      Dorsal, nombre, altura y puesto de cada jugador (sacado de la guía de la liga).
data/videos.csv          Enlace al vídeo de cada partido (se rellena a mano).
excels/                  Excel de partido de la app Afición FBM (opcionales).
data/jugadas/            Jugada a jugada de cada partido, leído de la app.
scripts/capturar_todo.py      Captura el jugada a jugada de los partidos que falten.
scripts/actualizar_datos.py   Genera data/liga.json a partir del jugada a jugada y de los Excel que haya.
```

Los datos solo salen del servidor después de iniciar sesión, así que aunque alguien abra la web no ve nada sin la contraseña.

## Subirla a Vercel (la primera vez)

1. Crea un repositorio **privado** en GitHub y sube esta carpeta tal cual.
2. Entra en vercel.com, pulsa **Add New → Project** e importa ese repositorio.
3. En la configuración del proyecto deja **Framework Preset: Other**. No hace falta tocar nada más: `vercel.json` ya indica que la web está en `public/`.
4. En **Settings → Environment Variables** añade:
   - `APP_USER` = el usuario de acceso
   - `APP_PASS` = la contraseña de acceso
   - `APP_SECRET` = una frase larga cualquiera (sirve para firmar la sesión; cámbiala y se cierran todas las sesiones)
5. Pulsa **Deploy**. Si cambias las variables después, vuelve a desplegar para que se apliquen.

## Actualizar los datos después de cada jornada

No hace falta descargar los Excel: todo sale del jugada a jugada de la app Afición FBM abierta en BlueStacks (Mac).

1. Solo la primera vez: en BlueStacks, Ajustes → Avanzado → activa **Android Debug Bridge**. En la Terminal: `brew install android-platform-tools`.
2. En la app, abre Villalba → PARTIDOS → Por jornadas y ejecuta, desde la carpeta del repositorio:
   ```
   caffeinate -dims python3 -u scripts/capturar_todo.py
   ```
   Entra solo en cada partido terminado que falte (los saca de `data/calendario.csv`), lo captura y comprueba que los puntos leídos coinciden con el marcador de la app (unos 7-8 minutos por partido). Se salta los que ya están y los que aún no se han jugado. Cierra los anuncios y funciona con la app en español o en inglés. Al terminar actualiza `data/liga.json`. Lo que hace queda en `jugadas/noche_log.txt`.
3. Sube los cambios a GitHub (`git add . && git commit -m "Jornada X" && git push`). Vercel vuelve a publicar la web solo.

Si la FBM cambia la fecha de un partido, corrígela en `data/calendario.csv`. Si aparece un jugador nuevo, añádelo a `data/plantillas.csv` con su puesto (mientras tanto, la web lo estima por sus números).

Los Excel son opcionales. Si metes el de un partido en `excels/`, se usa como dato oficial y la captura se compara con él jugador por jugador (hace falta `pip install -r scripts/requirements.txt` para leer Excel nuevos; los ya leídos quedan en `data/excel_cache.json`). Para regenerar los datos a mano: `python3 scripts/actualizar_datos.py`. Para capturar un solo partido: ábrelo en la pestaña EN VIVO y ejecuta `bash scripts/capturar_partido.sh`.

Las pantallas en bruto quedan en `jugadas/capturas/` (no se suben a GitHub) y el resultado en `data/jugadas/`.

## Vídeos de los partidos

`data/videos.csv` tiene una fila por partido jugado. Pega el enlace del vídeo (por ejemplo, un `.m3u8` de la retransmisión) al final de la fila de ese partido y ejecuta `python3 scripts/actualizar_datos.py`. En la web aparece un reproductor arriba del análisis de ese partido, una marca ▶ en el calendario y en los partidos de cada equipo, y la lista de vídeos del rival en su plan de partido. Los enlaces solo los ve quien inicia sesión.

## Probarla en tu ordenador (opcional)

Con Node instalado: `npm i -g vercel` y luego `vercel dev` dentro de la carpeta. Abre http://localhost:3000.

## Notas

- Las claves de cada equipo y jugador ("Cómo meterles mano", "Lo que hay que respetar", peligrosidad) se calculan solas comparando con la media de la liga, así que se actualizan con cada jornada.
- Algunos jugadores salen como "X NOMBRE" en los Excel: cuentan para los totales del equipo pero no aparecen en las tablas de jugadores.
- Las estadísticas avanzadas siguen las fórmulas habituales: posesiones = tiros de campo − rebotes ofensivos + pérdidas + 0,44 × tiros libres; TS% = puntos / (2 × (tiros de campo + 0,44 × libres)); USG% = jugadas que acaba un jugador sobre las del equipo mientras está en pista.
- **Nivel real**: diferencia de puntos por 100 posesiones descontando el nivel de los rivales que ha tenido cada equipo y si jugó en casa o fuera. De ahí sale el **pronóstico orientativo** de cada partido; con pocas jornadas es solo una referencia.
- **Con él / sin él**: diferencia de puntos del equipo cada 40 minutos con un jugador en pista y cuando está sentado (sale del +/- de los Excel). Solo se muestra si ha jugado al menos 100 minutos y ha descansado al menos 60.
- Para decidir quién es tirador o mal tirador de libres, los porcentajes con pocos tiros se acercan a la media de la liga, para no fiarse de una racha de dos partidos. El porcentaje que se enseña es siempre el real.
# villalba
