from flask import Flask, render_template, request, redirect, url_for, flash, session, send_from_directory, abort
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
import sqlite3, os, re, time
from datetime import datetime
import secrets
import string
import shutil
import requests

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, 'bolsa.db')
CV_DIR = os.path.join(BASE_DIR, 'uploads', 'cvs')
MAX_CV_SIZE = 5 * 1024 * 1024

app = Flask(__name__)
app.secret_key = 'cambiar-esta-clave-en-produccion'
app.config['MAX_CONTENT_LENGTH'] = MAX_CV_SIZE + 1024 * 1024
TURNSTILE_SITE_KEY = "0x4AAAAAAGoRucHawGdBdVFf"
TURNSTILE_SECRET_KEY = os.environ.get("TURNSTILE_SECRET_KEY")

@app.before_request
def proteger_sistema():
    return

@app.route('/verificacion', methods=['GET', 'POST'])
def verificacion():

    if request.method == 'POST':
        token = request.form.get('cf-turnstile-response')

        if not token:
            flash('Por favor, completá la verificación.')
            return redirect(url_for('verificacion'))

        if not TURNSTILE_SECRET_KEY:
            flash('No se encontró la clave secreta de Cloudflare.')
            return redirect(url_for('verificacion'))

        try:
            respuesta = requests.post(
                'https://challenges.cloudflare.com/turnstile/v0/siteverify',
                data={
                    'secret': TURNSTILE_SECRET_KEY,
                    'response': token
                },
                timeout=10
            )

            resultado = respuesta.json()

            if resultado.get('success'):
                session['turnstile_verificado'] = True
                return redirect(url_for('index'))

            flash('La verificación no fue válida. Intentá nuevamente.')

        except requests.RequestException:
            flash('No se pudo conectar con Cloudflare. Intentá nuevamente.')

    return render_template(
        'verificacion.html',
        site_key=TURNSTILE_SITE_KEY
    )

CAREERS = [
    'Analista Funcional de Sistemas Informáticos',
    'Desarrollador de Software',
    'Soporte de Infraestructura de la Tecnología de la Información'
]

def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    os.makedirs(CV_DIR, exist_ok=True)

    with db() as con:

        con.execute('''CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT, role TEXT NOT NULL, kind TEXT,
            full_name TEXT NOT NULL, username TEXT UNIQUE NOT NULL, email TEXT,
            career TEXT, password_hash TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP)''')

        # Columnas adicionales para usuarios
        columnas_users = {
            'account_status': "TEXT DEFAULT 'Activa'",
            'suspension_reason': 'TEXT',
            'failed_attempts': 'INTEGER DEFAULT 0',
            'locked_until': 'REAL DEFAULT 0'
        }

        for columna, tipo in columnas_users.items():
            existentes = [
                row['name']
                for row in con.execute("PRAGMA table_info(users)").fetchall()
            ]
            if columna not in existentes:
                con.execute(f"ALTER TABLE users ADD COLUMN {columna} {tipo}")

        # Crear tabla de empresas antes de agregar columnas
        con.execute('''CREATE TABLE IF NOT EXISTS companies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_name TEXT NOT NULL,
            username TEXT UNIQUE NOT NULL,
            contact_name TEXT,
            phone TEXT,
            password_hash TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )''')

        # Columnas adicionales para empresas
        columnas_companies = {
            'email': 'TEXT',
            'contact_surname': 'TEXT',
            'account_status': "TEXT DEFAULT 'Activa'",
            'suspension_reason': 'TEXT',
            'failed_attempts': 'INTEGER DEFAULT 0',
            'locked_until': 'REAL DEFAULT 0'
            }
        
        for columna, tipo in columnas_companies.items():
            existentes = [
                row['name']
                for row in con.execute(
                    "PRAGMA table_info(companies)"
                ).fetchall()
            ]

            if columna not in existentes:
                con.execute(
                    f"ALTER TABLE companies ADD COLUMN {columna} {tipo}"
                )

        # Agregar columnas de seguridad
        for table in ('users', 'companies'):
            columns = {
                row['name']
                for row in con.execute(
                    f'PRAGMA table_info({table})'
                ).fetchall()
            }

            if 'failed_attempts' not in columns:
                con.execute(
                    f'ALTER TABLE {table} ADD COLUMN failed_attempts INTEGER DEFAULT 0'
                )

            if 'locked_until' not in columns:
                con.execute(
                    f'ALTER TABLE {table} ADD COLUMN locked_until REAL DEFAULT 0'
                )

        # Agregar columnas de CV a usuarios
        user_columns = {
            row['name']
            for row in con.execute('PRAGMA table_info(users)').fetchall()
        }

        for column, definition in (
            ('cv_filename', 'TEXT'),
            ('cv_path', 'TEXT'),
            ('cv_uploaded_at', 'TEXT')
        ):
            if column not in user_columns:
                con.execute(
                    f'ALTER TABLE users ADD COLUMN {column} {definition}'
                )

        # Tabla de convocatorias
        con.execute('''CREATE TABLE IF NOT EXISTS calls (
            id INTEGER PRIMARY KEY AUTOINCREMENT, company_id INTEGER NOT NULL,
            title TEXT NOT NULL, call_type TEXT NOT NULL, career TEXT, subject TEXT,
            description TEXT, requirements TEXT, modality TEXT, period TEXT,
            published_at TEXT, expires_at TEXT,
            status TEXT DEFAULT 'Vigente')''')

        # Agregar columnas faltantes a convocatorias
        call_columns = {
            row['name']
            for row in con.execute('PRAGMA table_info(calls)').fetchall()
        }

        if 'location' not in call_columns:
            con.execute('ALTER TABLE calls ADD COLUMN location TEXT')

        if 'position' not in call_columns:
            con.execute('ALTER TABLE calls ADD COLUMN position TEXT')

        if 'start_date' not in call_columns:
            con.execute('ALTER TABLE calls ADD COLUMN start_date TEXT')

        if 'external_link' not in call_columns:
            con.execute('ALTER TABLE calls ADD COLUMN external_link TEXT')

        # Relación entre convocatorias y carreras destinatarias
        con.execute('''
            CREATE TABLE IF NOT EXISTS call_careers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                call_id INTEGER NOT NULL,
                career_name TEXT NOT NULL,
                UNIQUE(call_id, career_name),
                FOREIGN KEY(call_id) REFERENCES calls(id)
            )

        ''')

        # Tabla de carreras
        con.execute('''
            CREATE TABLE IF NOT EXISTS careers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE
            )
        ''')

        # Tabla de materias de cada carrera
        con.execute('''
            CREATE TABLE IF NOT EXISTS career_subjects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                career_id INTEGER NOT NULL,
                year_number INTEGER NOT NULL,
                subject_name TEXT NOT NULL,
                regimen TEXT NOT NULL,
                UNIQUE(career_id, year_number, subject_name),
                FOREIGN KEY(career_id) REFERENCES careers(id)
            )

        ''')

        # Tabla de postulaciones
        con.execute('''CREATE TABLE IF NOT EXISTS applications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            call_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            status TEXT DEFAULT 'Postulado',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(call_id, user_id))''')

        # Agregar columnas para conservar el CV presentado
        columnas = {
            fila['name']
            for fila in con.execute(
                "PRAGMA table_info(applications)"
            ).fetchall()
        }

        if 'cv_path_snapshot' not in columnas:
            con.execute(
                "ALTER TABLE applications ADD COLUMN cv_path_snapshot TEXT"
            )

        if 'cv_filename_snapshot' not in columnas:
            con.execute(
                "ALTER TABLE applications ADD COLUMN cv_filename_snapshot TEXT"
            )

          # Fecha en que se registró el resultado de una postulación
        columnas_applications = {
            row['name']
            for row in con.execute(
                "PRAGMA table_info(applications)"
            ).fetchall()
        }

        if 'result_at' not in columnas_applications:
            con.execute(
                "ALTER TABLE applications ADD COLUMN result_at TEXT"
            )

        # Tabla de entrevistas
        con.execute('''CREATE TABLE IF NOT EXISTS interviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            application_id INTEGER NOT NULL,
            date_time TEXT NOT NULL,
            modality TEXT,
            details TEXT,
            status TEXT DEFAULT 'Programada',
            result TEXT)''')

        # Agregar columnas adicionales a entrevistas
        columnas_entrevistas = {
            fila['name']
            for fila in con.execute(
                "PRAGMA table_info(interviews)"
            ).fetchall()
        }

        if 'location' not in columnas_entrevistas:
            con.execute(
                "ALTER TABLE interviews ADD COLUMN location TEXT"
            )

        if 'meeting_link' not in columnas_entrevistas:
            con.execute(
                "ALTER TABLE interviews ADD COLUMN meeting_link TEXT"
            )

        # Las postulaciones preseleccionadas que ya tienen entrevista pasan a Entrevista programada.
        con.execute("""
            UPDATE applications
            SET status = 'Entrevista programada'
            WHERE id IN (
                SELECT application_id
                FROM interviews
            )
            AND status = 'Preseleccionado'
        """)

        # Las que no tienen entrevista vuelven a Postulado.
        con.execute("""
            UPDATE applications
            SET status = 'Postulado'
            WHERE status = 'Preseleccionado'
        """)

        # Cargar carreras y planes de estudio
        planes_estudio = {
            'Analista Funcional de Sistemas Informáticos': {
                1: [
                    ('Comunicación', 'Cuatrimestre 1'),
                    ('Unidad de Definición Institucional I', 'Cuatrimestre 2'),
                    ('Matemática', 'Anual'),
                    ('Inglés Técnico I', 'Anual'),
                    ('Psicosociología de las Organizaciones', 'Anual'),
                    ('Modelos de Negocios', 'Anual'),
                    ('Arquitectura de las Computadoras', 'Anual'),
                    ('Gestión de Software I', 'Anual'),
                    ('Análisis de Sistemas Organizacionales', 'Anual')
                ],
                2: [
                    ('Problemáticas Socio Contemporáneas', 'Cuatrimestre 1'),
                    ('Unidad de Definición Institucional II', 'Cuatrimestre 2'),
                    ('Inglés Técnico II', 'Anual'),
                    ('Estadística', 'Anual'),
                    ('Innovación y Desarrollo Emprendedor', 'Anual'),
                    ('Gestión de Software II', 'Anual'),
                    ('Estrategias de Negocios', 'Anual'),
                    ('Desarrollo de Sistemas', 'Anual'),
                    ('Práctica Profesionalizante I', 'Anual')
                ],
                3: [
                    ('Ética y Responsabilidad Social', 'Cuatrimestre 1'),
                    ('Derecho y Legislación Laboral', 'Cuatrimestre 2'),
                    ('Redes y Comunicaciones', 'Anual'),
                    ('Seguridad de los Sistemas', 'Anual'),
                    ('Bases de Datos', 'Anual'),
                    ('Sistema de Información Organizacional', 'Anual'),
                    ('Desarrollo de Sistemas Web', 'Anual'),
                    ('Práctica Profesionalizante II', 'Anual')
                ]
            },

            'Desarrollador de Software': {
                1: [
                    ('Comunicación', 'Cuatrimestre 1'),
                    ('Unidad de Definición Institucional I', 'Cuatrimestre 2'),
                    ('Matemática', 'Anual'),
                    ('Inglés Técnico I', 'Anual'),
                    ('Administración', 'Anual'),
                    ('Tecnología de la Información', 'Anual'),
                    ('Lógica y Estructura de Datos', 'Anual'),
                    ('Ingeniería de Software I', 'Anual'),
                    ('Sistemas Operativos', 'Anual')
                ],
                2: [
                    ('Problemáticas Socio Contemporáneas', 'Cuatrimestre 1'),
                    ('Unidad de Definición Institucional II', 'Cuatrimestre 2'),
                    ('Inglés Técnico II', 'Anual'),
                    ('Innovación y Desarrollo Emprendedor', 'Anual'),
                    ('Estadística', 'Anual'),
                    ('Programación I', 'Anual'),
                    ('Ingeniería de Software II', 'Anual'),
                    ('Bases de Datos I', 'Anual'),
                    ('Práctica Profesionalizante I', 'Anual')
                ],
                3: [
                    ('Ética y Responsabilidad Social', 'Cuatrimestre 1'),
                    ('Derecho y Legislación Laboral', 'Cuatrimestre 2'),
                    ('Redes y Comunicación', 'Anual'),
                    ('Programación II', 'Anual'),
                    ('Gestión de Proyectos de Software', 'Anual'),
                    ('Bases de Datos II', 'Anual'),
                    ('Práctica Profesionalizante II', 'Anual')
                ]
            },

            'Soporte de Infraestructura de la Tecnología de la Información': {
                1: [
                    ('Comunicación', 'Cuatrimestre 1'),
                    ('Unidad de Definición Institucional I', 'Cuatrimestre 2'),
                    ('Matemática', 'Anual'),
                    ('Física Aplicada a las Tecnologías de la Información', 'Anual'),
                    ('Administración', 'Anual'),
                    ('Inglés Técnico', 'Anual'),
                    ('Arquitectura de las Computadoras', 'Anual'),
                    ('Lógica y Programación', 'Anual'),
                    ('Infraestructura de Redes I', 'Anual')
                ],
                2: [
                    ('Problemáticas Socio Contemporáneas', 'Cuatrimestre 1'),
                    ('Unidad de Definición Institucional II', 'Cuatrimestre 2'),
                    ('Innovación y Desarrollo Emprendedor', 'Anual'),
                    ('Estadística', 'Anual'),
                    ('Sistemas Operativos', 'Anual'),
                    ('Algoritmos y Estructura de Datos', 'Anual'),
                    ('Bases de Datos', 'Anual'),
                    ('Infraestructura de Redes II', 'Anual'),
                    ('Práctica Profesionalizante I', 'Anual')
                ],
                3: [
                    ('Ética y Responsabilidad Social', 'Cuatrimestre 1'),
                    ('Derecho y Legislación Laboral', 'Cuatrimestre 2'),
                    ('Administración de Bases de Datos', 'Anual'),
                    ('Integridad y Migración de Datos', 'Anual'),
                    ('Seguridad de los Sistemas', 'Anual'),
                    ('Administración de Sistemas Operativos y Redes', 'Anual'),
                    ('Práctica Profesionalizante II', 'Anual')
                ]
            }
        }

        for nombre_carrera, años in planes_estudio.items():
            con.execute(
                'INSERT OR IGNORE INTO careers (name) VALUES (?)',
                (nombre_carrera,)
            )

            carrera = con.execute(
                'SELECT id FROM careers WHERE name = ?',
                (nombre_carrera,)
            ).fetchone()

            for año, materias in años.items():
                for materia, regimen in materias:
                    con.execute('''
                        INSERT OR IGNORE INTO career_subjects
                        (career_id, year_number, subject_name, regimen)
                        VALUES (?, ?, ?, ?)
                    ''', (
                        carrera['id'],
                        año,
                        materia,
                        regimen
                    ))

        # Crear administrador Contraseña: 123456
        admin_email = 'roselli.dante@terciariourquiza.edu.ar'

        admin = con.execute(
            'SELECT id FROM users WHERE username=? OR email=?',
            (admin_email, admin_email)
        ).fetchone()

        if not admin:
            con.execute('''INSERT INTO users(
                role, full_name, username, email, password_hash
            ) VALUES(?,?,?,?,?)''', (
                'admin',
                'Administrador',
                admin_email,
                admin_email,
                generate_password_hash('123456')
            ))

@app.route('/administrador/carreras')
def administrador_carreras():
    if session.get('role') != 'admin':
        return 'Acceso no autorizado', 403

    with db() as con:
        carreras = con.execute('''
            SELECT id, name
            FROM careers
            ORDER BY name COLLATE NOCASE
        ''').fetchall()

    return render_template(
        'administrador_carreras.html',
        carreras=carreras
    )

@app.route('/administrador/carreras/<int:carrera_id>')
def administrador_carrera_detalle(carrera_id):
    if session.get('role') != 'admin':
        return 'Acceso no autorizado', 403

    with db() as con:
        carrera = con.execute('''
            SELECT id, name
            FROM careers
            WHERE id = ?
        ''', (carrera_id,)).fetchone()

        if not carrera:
            return 'Carrera no encontrada', 404

        materias = con.execute('''
            SELECT id, year_number, subject_name, regimen
            FROM career_subjects
            WHERE career_id = ?
            ORDER BY year_number,
                     CASE regimen
                         WHEN 'Cuatrimestre 1' THEN 1
                         WHEN 'Cuatrimestre 2' THEN 2
                         ELSE 3
                     END,
                     subject_name COLLATE NOCASE
        ''', (carrera_id,)).fetchall()

    materias_por_año = {
        1: [],
        2: [],
        3: []
    }

    for materia in materias:
        materias_por_año[materia['year_number']].append(materia)

    return render_template(
        'administrador_carrera_detalle.html',
        carrera=carrera,
        materias_por_año=materias_por_año
    )

@app.route(
    '/administrador/carreras/<int:carrera_id>/materia/<int:materia_id>/editar',
    methods=['POST']
)
def administrador_editar_materia(carrera_id, materia_id):
    if session.get('role') != 'admin':
        return 'Acceso no autorizado', 403

    nombre = request.form.get('subject_name', '').strip()
    regimen = request.form.get('regimen', '').strip()

    regimenes_validos = {
    'Anual': 'Anual',
    'Cuatrimestre 1': 'Cuatr. 1',
    'Cuatrimestre 2': 'Cuatr. 2',
    'Cuatr. 1': 'Cuatr. 1',
    'Cuatr. 2': 'Cuatr. 2'
    }
    
    if not nombre:
        flash('El nombre de la materia no puede quedar vacío.')
        return redirect(url_for(
            'administrador_carrera_detalle',
            carrera_id=carrera_id
        ))

    if regimen not in regimenes_validos:
        flash('El régimen seleccionado no es válido.')
        return redirect(url_for(
            'administrador_carrera_detalle',
            carrera_id=carrera_id
        ))

    regimen = regimenes_validos[regimen]

    with db() as con:
        materia = con.execute('''
            SELECT id, year_number, subject_name, regimen
            FROM career_subjects
            WHERE id = ? AND career_id = ?
        ''', (materia_id, carrera_id)).fetchone()

        if not materia:
            flash('No se encontró la materia.')
        else:
            duplicada = con.execute('''
                SELECT id
                FROM career_subjects
                WHERE career_id = ?
                  AND year_number = ?
                  AND subject_name = ?
                  AND id != ?
            ''', (
                carrera_id,
                materia['year_number'],
                nombre,
                materia_id
            )).fetchone()

            if duplicada:
                flash('Ya existe una materia con ese nombre en este año.')
            else:
                con.execute('''
                    UPDATE career_subjects
                    SET subject_name = ?, regimen = ?
                    WHERE id = ? AND career_id = ?
                ''', (nombre, regimen, materia_id, carrera_id))

                flash('La materia se actualizó correctamente.')

    return redirect(url_for(
        'administrador_carrera_detalle',
        carrera_id=carrera_id
    ))

@app.route('/administrador/resultados')
def administrador_resultados():

    if session.get('role') != 'admin':
        abort(403)

    with db() as con:
        resultados = con.execute("""
            SELECT
                a.id AS application_id,
                u.full_name AS postulante,
                c.title AS convocatoria,
                co.company_name AS empresa,
                i.date_time AS fecha_entrevista,
                c.status AS estado_convocatoria,
                i.status AS estado_entrevista,
                a.status AS resultado_postulacion

            FROM applications a

            JOIN users u
                ON u.id = a.user_id

            JOIN calls c
                ON c.id = a.call_id

            JOIN companies co
                ON co.id = c.company_id

            LEFT JOIN interviews i
                ON i.id = (
                    SELECT i2.id
                    FROM interviews i2
                    WHERE i2.application_id = a.id
                    ORDER BY i2.date_time DESC, i2.id DESC
                    LIMIT 1
                )

            WHERE u.role = 'applicant'

            ORDER BY
                CASE WHEN i.date_time IS NULL THEN 1 ELSE 0 END,
                i.date_time DESC,
                u.full_name COLLATE NOCASE
        """).fetchall()

    lista_resultados = []

    for fila in resultados:

        if fila['estado_convocatoria'] == 'Vencida':
            estado_convocatoria = 'Vencida'
        elif fila['estado_convocatoria'] == 'Cerrada':
            estado_convocatoria = 'Finalizada'
        else:
            estado_convocatoria = 'Vigente'

        if fila['fecha_entrevista']:
            estado_entrevista = (
                'Realizada'
                if fila['resultado_postulacion'] in ('Aprobado', 'No aprobado')
                else 'Programada'
            )
            fecha_entrevista = fila['fecha_entrevista']
        else:
            estado_entrevista = '—'
            fecha_entrevista = '—'

        if fila['resultado_postulacion'] == 'Aprobado':
            resultado = 'Seleccionado'
        elif fila['resultado_postulacion'] == 'No aprobado':
            resultado = 'No seleccionado'
        else:
            resultado = 'En espera'

        lista_resultados.append({
            'postulante': fila['postulante'],
            'convocatoria': fila['convocatoria'],
            'empresa': fila['empresa'],
            'fecha_entrevista': fecha_entrevista,
            'estado_convocatoria': estado_convocatoria,
            'estado_entrevista': estado_entrevista,
            'resultado': resultado
        })

    return render_template(
        'administrador_resultados.html',
        resultados=lista_resultados
    )

@app.route('/administrador/reportes')
def administrador_reportes():

    if session.get('role') != 'admin':
        abort(403)

    hoy = datetime.now().strftime('%Y-%m-%d')

    fecha_desde = request.args.get('desde', hoy).strip()
    fecha_hasta = request.args.get('hasta', hoy).strip()

    try:
        desde = datetime.strptime(fecha_desde, '%Y-%m-%d')
        hasta = datetime.strptime(fecha_hasta, '%Y-%m-%d')

        if desde > hasta:
            raise ValueError

    except ValueError:
        flash('Seleccioná un período válido. La fecha inicial no puede ser posterior a la final.')
        fecha_desde = hoy
        fecha_hasta = hoy

    with db() as con:

        # Convocatorias publicadas durante el período
        convocatorias = con.execute("""
            SELECT COUNT(*) AS total
            FROM calls
            WHERE date(published_at) BETWEEN ? AND ?
        """, (fecha_desde, fecha_hasta)).fetchone()['total']

        # Entrevistas programadas para el período
        entrevistas = con.execute("""
            SELECT COUNT(*) AS total
            FROM interviews
            WHERE date(date_time) BETWEEN ? AND ?
        """, (fecha_desde, fecha_hasta)).fetchone()['total']

        # Resultados definitivos registrados durante el período
        seleccionados = con.execute("""
            SELECT COUNT(*) AS total
            FROM applications
            WHERE status = 'Aprobado'
              AND date(result_at) BETWEEN ? AND ?
        """, (fecha_desde, fecha_hasta)).fetchone()['total']

        no_seleccionados = con.execute("""
            SELECT COUNT(*) AS total
            FROM applications
            WHERE status = 'No aprobado'
              AND date(result_at) BETWEEN ? AND ?
        """, (fecha_desde, fecha_hasta)).fetchone()['total']

        # Postulantes registrados durante el período
        postulantes = con.execute("""
            SELECT COUNT(*) AS total
            FROM users
            WHERE role = 'applicant'
              AND date(created_at) BETWEEN ? AND ?
        """, (fecha_desde, fecha_hasta)).fetchone()['total']

        # Empresas registradas durante el período
        empresas = con.execute("""
            SELECT COUNT(*) AS total
            FROM companies
            WHERE date(created_at) BETWEEN ? AND ?
        """, (fecha_desde, fecha_hasta)).fetchone()['total']

        # Empresas activas registradas durante el período
        empresas_alta = con.execute("""
            SELECT COUNT(*) AS total
            FROM companies
            WHERE date(created_at) BETWEEN ? AND ?
              AND account_status = 'Activa'
        """, (fecha_desde, fecha_hasta)).fetchone()['total']

        # Empresas dadas de baja registradas durante el período
        empresas_baja = con.execute("""
            SELECT COUNT(*) AS total
            FROM companies
            WHERE date(created_at) BETWEEN ? AND ?
              AND account_status = 'Dada de baja'
        """, (fecha_desde, fecha_hasta)).fetchone()['total']

    evaluados = seleccionados + no_seleccionados

    if evaluados:
        porcentaje_seleccionados = round(
            seleccionados * 100 / evaluados, 2
        )
        porcentaje_no_seleccionados = round(
            no_seleccionados * 100 / evaluados, 2
        )
    else:
        porcentaje_seleccionados = 0
        porcentaje_no_seleccionados = 0

    return render_template(
        'administrador_reportes.html',
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        convocatorias=convocatorias,
        entrevistas=entrevistas,
        seleccionados=seleccionados,
        no_seleccionados=no_seleccionados,
        evaluados=evaluados,
        porcentaje_seleccionados=porcentaje_seleccionados,
        porcentaje_no_seleccionados=porcentaje_no_seleccionados,
        postulantes=postulantes,
        empresas=empresas,
        empresas_alta=empresas_alta,
        empresas_baja=empresas_baja
    )

@app.route('/administrador/reportes/postulantes')
def administrador_reporte_postulantes():

    if session.get('role') != 'admin':
        abort(403)

    hoy = datetime.now().strftime('%Y-%m-%d')
    desde = request.args.get('desde', hoy).strip()
    hasta = request.args.get('hasta', hoy).strip()

    try:
        fecha_desde = datetime.strptime(desde, '%Y-%m-%d')
        fecha_hasta = datetime.strptime(hasta, '%Y-%m-%d')

        if fecha_desde > fecha_hasta:
            raise ValueError

    except ValueError:
        abort(400)

    with db() as con:
        cantidades = con.execute("""
            SELECT kind, COUNT(*) AS total
            FROM users
            WHERE role = 'applicant'
              AND date(created_at) BETWEEN ? AND ?
            GROUP BY kind
        """, (desde, hasta)).fetchall()

    alumnos = 0
    docentes = 0

    for fila in cantidades:
        if fila['kind'] == 'Alumno/Egresado':
            alumnos = fila['total']
        elif fila['kind'] == 'Docente':
            docentes = fila['total']

    return render_template(
        'administrador_reporte_postulantes.html',
        desde=desde,
        hasta=hasta,
        alumnos=alumnos,
        docentes=docentes,
        total=alumnos + docentes
    )

@app.route('/administrador/reportes/seleccion')
def administrador_reporte_seleccion():

    if session.get('role') != 'admin':
        abort(403)

    hoy = datetime.now().strftime('%Y-%m-%d')
    desde = request.args.get('desde', hoy).strip()
    hasta = request.args.get('hasta', hoy).strip()

    try:
        fecha_desde = datetime.strptime(desde, '%Y-%m-%d')
        fecha_hasta = datetime.strptime(hasta, '%Y-%m-%d')

        if fecha_desde > fecha_hasta:
            raise ValueError

    except ValueError:
        abort(400)

    with db() as con:
        resultados = con.execute("""
            SELECT
                u.full_name AS postulante,
                c.title AS convocatoria,
                co.company_name AS empresa,
                a.status AS resultado,
                a.result_at AS fecha_resultado
            FROM applications a
            JOIN users u ON u.id = a.user_id
            JOIN calls c ON c.id = a.call_id
            JOIN companies co ON co.id = c.company_id
            WHERE a.status IN ('Aprobado', 'No aprobado')
              AND date(a.result_at) BETWEEN ? AND ?
            ORDER BY a.result_at DESC
        """, (desde, hasta)).fetchall()

    return render_template(
        'administrador_reporte_seleccion.html',
        desde=desde,
        hasta=hasta,
        resultados=resultados
    )

def actualizar_convocatorias_vencidas():
    with db() as con:
        con.execute("""
            UPDATE calls
            SET status = 'Vencida'
            WHERE status = 'Vigente'
              AND expires_at IS NOT NULL
              AND expires_at != ''
              AND date(expires_at) < date('now')
        """)

def secure_password(password):
    return bool(
        password
        and len(password) <= 10
        and re.search(r'[A-Z]', password)
        and re.search(r'[a-z]', password)
        and re.search(r'\d', password)
    )

def generar_password_segura():
    caracteres = string.ascii_letters + string.digits

    while True:
        password = ''.join(
            secrets.choice(caracteres) for _ in range(10)
        )

        if (re.search(r'[A-Z]', password)
                and re.search(r'[a-z]', password)
                and re.search(r'\d', password)):
            return password

def cuenta_bloqueada(cuenta):
    try:
        locked_until = float(cuenta['locked_until'] or 0)
    except (TypeError, ValueError):
        return False

    return time.time() < locked_until

def tiempo_restante(cuenta):
    try:
        locked_until = float(cuenta['locked_until'] or 0)
    except (TypeError, ValueError):
        return 1

    seconds = int(locked_until - time.time())
    return max(1, (seconds + 59) // 60)

def registrar_intento_fallido(con, table, account_id):
    if table not in ('users', 'companies'):
        raise ValueError('Tabla no permitida')

    con.execute(
        f'UPDATE {table} SET failed_attempts = failed_attempts + 1 WHERE id = ?',
        (account_id,)
    )

    row = con.execute(
        f'SELECT failed_attempts FROM {table} WHERE id = ?',
        (account_id,)
    ).fetchone()

    if row and row['failed_attempts'] >= 2:
        con.execute(
            f'UPDATE {table} SET failed_attempts = 0, locked_until = ? WHERE id = ?',
            (time.time() + 900, account_id)
        )
        return True

    return False

def reiniciar_intentos(con, table, account_id):
    if table not in ('users', 'companies'):
        raise ValueError('Tabla no permitida')

    con.execute(
        f'UPDATE {table} SET failed_attempts = 0, locked_until = 0 WHERE id = ?',
        (account_id,)
    )

def applicant_required():
    return session.get('role') == 'applicant' and bool(session.get('user_id'))

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/registro/postulantes', methods=['GET', 'POST'])
def registro_postulantes():
    if request.method == 'POST':
        kind = request.form.get('kind', '')
        name = request.form.get('full_name', '').strip()
        email = request.form.get('email', '').strip().lower()
        career = request.form.get('career', '') if kind == 'Alumno/Egresado' else None
        password = request.form.get('password', '')

        if kind not in ('Alumno/Egresado', 'Docente') or not name or not email or not secure_password(password):
            flash('La contraseña debe tener como máximo 10 caracteres e incluir mayúsculas, minúsculas y números.')
            return render_template('registro_postulantes.html', careers=CAREERS)

        if kind == 'Alumno/Egresado':
            if not re.fullmatch(r'\d+@terciariourquiza\.edu\.ar', email) or career not in CAREERS:
                flash('Alumno/Egresado: ingresá DNI@terciariourquiza.edu.ar')
                return render_template('registro_postulantes.html', careers=CAREERS)

        elif not re.fullmatch(r'[a-z]+\.[a-z]+@terciariourquiza\.edu\.ar', email):
            flash('Docente: ingresá apellido.nombre@terciariourquiza.edu.ar.')
            return render_template('registro_postulantes.html', careers=CAREERS)

        try:
            with db() as con:
                con.execute('''INSERT INTO users(role,kind,full_name,username,email,career,password_hash)
                               VALUES(?,?,?,?,?,?,?)''',
                            ('applicant', kind, name, email, email, career, generate_password_hash(password)))

            flash('Registro realizado. Ya podés iniciar sesión.')
            return redirect(url_for('login_postulantes'))

        except sqlite3.IntegrityError:
            flash('Ese email ya está registrado.')

    return render_template('registro_postulantes.html', careers=CAREERS)

@app.route('/login/postulantes', methods=['GET', 'POST'])
def login_postulantes():
    if request.method == 'POST':
        username = request.form.get('username', '').strip().lower()
        password = request.form.get('password', '')

        with db() as con:
            user = con.execute(
                'SELECT * FROM users WHERE username=? AND role=?',
                (username, 'applicant')
            ).fetchone()

            if user:

                if user['account_status'] == 'Dada de baja':
                    flash('Esta cuenta fue dada de baja. No podés ingresar.')

                elif cuenta_bloqueada(user):
                    flash(
                        f'Cuenta bloqueada. Volvé a intentar dentro de '
                        f'{tiempo_restante(user)} minutos.'
                    )

                elif check_password_hash(user['password_hash'], password):
                    reiniciar_intentos(con, 'users', user['id'])

                    session.clear()
                    session.update(
                        user_id=user['id'],
                        role='applicant',
                        name=user['full_name']
                    )

                    return redirect(url_for('inicio_postulante'))

                elif registrar_intento_fallido(con, 'users', user['id']):
                    flash(
                        'Fallaste 2 intentos. Tu cuenta quedó bloqueada '
                        'durante 15 minutos.'
                    )

                else:
                    flash('Contraseña incorrecta. Te queda 1 intento.')

            else:
                flash('Usuario o contraseña incorrectos.')

    return render_template(
        'login.html',
        title='Ingreso de postulantes',
        login_label='Email'
    )

@app.route('/registro/empresa', methods=['GET', 'POST'])
def registro_empresa():
    if request.method == 'POST':
        company = request.form.get('company_name', '').strip()
        contact = request.form.get('contact_name', '').strip()
        surname = request.form.get('contact_surname', '').strip()
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        username = company.casefold()

        if not company or not contact or not surname or not email or not secure_password(password):
            flash('Completá todos los campos. La contraseña debe tener hasta 10 caracteres, con mayúsculas, minúsculas y números.')
            return render_template('registro_empresa.html')

        if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email):
            flash('Ingresá un correo electrónico válido.')
            return render_template('registro_empresa.html')

        try:
            with db() as con:

                existente = con.execute("""
                    SELECT id
                    FROM companies
                    WHERE LOWER(TRIM(email)) = ?
                """, (email,)).fetchone()

                if existente:
                    flash('Ya existe una empresa registrada con ese correo electrónico.')
                    return render_template('registro_empresa.html')

                con.execute("""
                    INSERT INTO companies (
                        company_name,
                        username,
                        contact_name,
                        contact_surname,
                        email,
                        phone,
                        password_hash,
                        account_status
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'Activa')
                """, (
                    company,
                    username,
                    contact,
                    surname,
                    email,
                    '',
                    generate_password_hash(password)
                ))

            flash('Empresa registrada correctamente. Ya podés iniciar sesión.')
            return redirect(url_for('login_empresa'))

        except sqlite3.IntegrityError:
            flash('Ya existe una empresa registrada con ese nombre.')

    return render_template('registro_empresa.html')

@app.route('/login/empresa', methods=['GET', 'POST'])
def login_empresa():

    if request.method == 'POST':

        username = request.form.get('username', '').strip().casefold()
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')

        with db() as con:

            company = con.execute("""
                SELECT *
                FROM companies
                WHERE LOWER(TRIM(company_name)) = ?
                  AND LOWER(TRIM(email)) = ?
            """, (username, email)).fetchone()

            if company:

                if company['account_status'] == 'Dada de baja':
                    flash('Esta cuenta fue dada de baja. No podés ingresar.')

                elif cuenta_bloqueada(company):

                    flash(
                        f'Cuenta bloqueada. Volvé a intentar dentro de '
                        f'{tiempo_restante(company)} minutos.'
                    )

                elif check_password_hash(company['password_hash'], password):

                    reiniciar_intentos(con, 'companies', company['id'])

                    session.clear()

                    session.update(
                        company_id=company['id'],
                        role='company',
                        name=company['company_name']
                    )

                    return redirect(url_for('inicio_empresa'))

                elif registrar_intento_fallido(con, 'companies', company['id']):

                    flash(
                        'Fallaste 2 intentos. Tu cuenta quedó bloqueada '
                        'durante 15 minutos.'
                    )

                else:

                    flash('Contraseña incorrecta. Te queda 1 intento.')

            else:
                flash('Nombre de empresa o correo electrónico incorrectos.')

    return render_template(
        'login.html',
        title='Ingreso de empresas',
        login_label='Nombre de la empresa',
        show_email=True
    )

@app.route('/login/administrador', methods=['GET', 'POST'])
def login_admin():
    if request.method == 'POST':
        username = request.form.get('username', '').strip().lower()
        password = request.form.get('password', '')
        with db() as con:
            user = con.execute('SELECT * FROM users WHERE username=? AND role=?',
                               (username, 'admin')).fetchone()
            if user:
                if cuenta_bloqueada(user):
                    flash(f'Cuenta bloqueada. Volvé a intentar dentro de {tiempo_restante(user)} minutos.')
                elif check_password_hash(user['password_hash'], password):
                    reiniciar_intentos(con, 'users', user['id'])
                    session.clear()
                    session.update(user_id=user['id'], role='admin', name=user['full_name'])
                    return redirect(url_for('inicio_administrador'))
                elif registrar_intento_fallido(con, 'users', user['id']):
                    flash('Fallaste 2 intentos. Tu cuenta quedó bloqueada durante 15 minutos.')
                else:
                    flash('Contraseña incorrecta. Te queda 1 intento.')
            else:
                flash('Credenciales incorrectas.')
    return render_template('login.html', title='Ingreso de administrador', login_label='Email')

@app.route('/inicio/administrador')
def inicio_administrador():

    if not session.get('role'):
        return redirect(url_for('index'))

    if session['role'] == 'applicant':
        return redirect(url_for('inicio_postulante'))

    actualizar_convocatorias_vencidas()

    if session['role'] == 'company':

        company_id = session['company_id']

        with db() as con:

            total_calls = con.execute("""
                SELECT COUNT(*)
                FROM calls
                WHERE company_id = ?
                  AND status = 'Vigente'
                  AND (
                      expires_at IS NULL
                      OR expires_at = ''
                      OR date(expires_at) >= date('now')
                  )
            """, (company_id,)).fetchone()[0]

            total_applicants = con.execute("""
                SELECT COUNT(DISTINCT a.user_id)
                FROM applications a
                JOIN calls c ON c.id = a.call_id
                WHERE c.company_id = ?
            """, (company_id,)).fetchone()[0]

            total_interviews = con.execute("""
                SELECT COUNT(*)
                FROM interviews i
                JOIN applications a ON a.id = i.application_id
                JOIN calls c ON c.id = a.call_id
                WHERE c.company_id = ?
                  AND i.status = 'Programada'
            """, (company_id,)).fetchone()[0]

            calls = con.execute("""
                SELECT
                    c.id,
                    c.title,
                    c.expires_at,
                    (
                        SELECT COUNT(*)
                        FROM applications a
                        WHERE a.call_id = c.id
                    ) AS applicant_count
                FROM calls c
                WHERE c.company_id = ?
                  AND c.status = 'Vigente'
                  AND (
                      c.expires_at IS NULL
                      OR c.expires_at = ''
                      OR date(c.expires_at) >= date('now')
                  )
                ORDER BY c.expires_at ASC
                LIMIT 10
            """, (company_id,)).fetchall()

        return render_template(
            'inicio_empresa.html',
            name=session.get('name'),
            total_calls=total_calls,
            total_applicants=total_applicants,
            total_interviews=total_interviews,
            calls=calls
        )

    if session['role'] == 'admin':

         with db() as con:

            # Convocatorias vigentes
            total_convocatorias = con.execute("""
                SELECT COUNT(*)
                FROM calls
                WHERE status = 'Vigente'
                  AND (
                      expires_at IS NULL
                      OR expires_at = ''
                      OR date(expires_at) >= date('now')
                  )
            """).fetchone()[0]

            # Total de postulaciones
            total_postulaciones = con.execute("""
                SELECT COUNT(*)
                FROM applications
            """).fetchone()[0]

            # Total de entrevistas
            total_entrevistas = con.execute("""
                SELECT COUNT(*)
                FROM interviews
            """).fetchone()[0]

            # Total de empresas
            total_empresas = con.execute("""
                SELECT COUNT(*)
                FROM companies
            """).fetchone()[0]

            # Últimos resultados registrados
            ultimos_resultados = con.execute("""
                SELECT
                    u.full_name,
                    c.title AS convocatoria,
                    a.status AS resultado
                FROM applications a
                JOIN users u ON u.id = a.user_id
                JOIN calls c ON c.id = a.call_id
                WHERE a.status IN ('Aprobado', 'No aprobado')
                ORDER BY a.created_at DESC
                LIMIT 5
            """).fetchall()

    return render_template(
        'inicio_administrador.html',
        name=session.get('name'),
        total_convocatorias=total_convocatorias,
        total_postulaciones=total_postulaciones,
        total_entrevistas=total_entrevistas,
        total_empresas=total_empresas,
        ultimos_resultados=ultimos_resultados
    )

@app.route('/administrador/usuarios')
def administrador_usuarios():

    if session.get('role') != 'admin':
        flash('No tenés permiso para acceder a esta sección.')
        return redirect(url_for('index'))

    with db() as con:

        usuarios = con.execute("""
            SELECT
                id,
                full_name AS nombre,
                email AS correo,
                'Postulante' AS rol,
                account_status AS estado,
                suspension_reason AS motivo,
                failed_attempts,
                locked_until
            FROM users
            WHERE role = 'applicant'

            UNION ALL

            SELECT
                id,
                company_name AS nombre,
                email AS correo,
                'Empresa' AS rol,
                account_status AS estado,
                suspension_reason AS motivo,
                failed_attempts,
                locked_until
            FROM companies

            ORDER BY nombre COLLATE NOCASE
        """).fetchall()

    return render_template(
        'administrador_usuarios.html',
        usuarios=usuarios,
        ahora=time.time()
    )

@app.route('/administrador/usuarios/dar-de-baja', methods=['POST'])
def dar_de_baja_usuario():

    if session.get('role') != 'admin':
        flash('No tenés permiso para realizar esta acción.')
        return redirect(url_for('index'))

    try:
        account_id = int(request.form.get('account_id', ''))
    except (TypeError, ValueError):
        flash('La cuenta seleccionada no es válida.')
        return redirect(url_for('administrador_usuarios'))

    account_role = request.form.get('account_role', '')
    reason = request.form.get('suspension_reason', '').strip()

    if account_id <= 0 or account_role not in ('Postulante', 'Empresa'):
        flash('Los datos de la cuenta no son válidos.')
        return redirect(url_for('administrador_usuarios'))

    if not reason:
        flash('Tenés que ingresar el motivo de la baja.')
        return redirect(url_for('administrador_usuarios'))

    if len(reason) > 1000:
        flash('El motivo no puede superar los 1000 caracteres.')
        return redirect(url_for('administrador_usuarios'))

    if account_role == 'Postulante':
        table = 'users'
        condition = "id = ? AND role = 'applicant'"
    else:
        table = 'companies'
        condition = 'id = ?'

    with db() as con:

        cuenta = con.execute(
            f"SELECT id, account_status FROM {table} WHERE {condition}",
            (account_id,)
        ).fetchone()

        if not cuenta:
            flash('No se encontró la cuenta seleccionada.')
            return redirect(url_for('administrador_usuarios'))

        if cuenta['account_status'] == 'Dada de baja':
            flash('La cuenta ya estaba dada de baja.')
            return redirect(url_for('administrador_usuarios'))

        con.execute(
            f"""
            UPDATE {table}
            SET account_status = 'Dada de baja',
                suspension_reason = ?,
                failed_attempts = 0,
                locked_until = 0
            WHERE id = ?
            """,
            (reason, account_id)
        )

    flash('La cuenta fue dada de baja correctamente.')

    return redirect(url_for('administrador_usuarios'))

@app.route('/administrador/empresas')
def administrador_empresas():

    if session.get('role') != 'admin':
        flash('No tenés permiso para acceder a esta sección.')
        return redirect(url_for('index'))

    with db() as con:

        empresas = con.execute("""
            SELECT
                id,
                company_name,
                contact_name,
                contact_surname,
                email,
                suspension_reason,
                account_status
            FROM companies
            WHERE account_status = 'Dada de baja'
            ORDER BY company_name COLLATE NOCASE
        """).fetchall()

    return render_template(
        'administrador_empresas.html',
        empresas=empresas
    )

@app.route('/administrador/empresas/reactivar/<int:company_id>', methods=['POST'])
def reactivar_empresa(company_id):

    if session.get('role') != 'admin':
        flash('No tenés permiso para realizar esta acción.')
        return redirect(url_for('index'))

    with db() as con:

        empresa = con.execute("""
            SELECT id, company_name, account_status
            FROM companies
            WHERE id = ?
        """, (company_id,)).fetchone()

        if not empresa:
            flash('No se encontró la empresa.')
            return redirect(url_for('administrador_empresas'))

        if empresa['account_status'] != 'Dada de baja':
            flash('La empresa no se encuentra dada de baja.')
            return redirect(url_for('administrador_empresas'))

        con.execute("""
            UPDATE companies
            SET account_status = 'Activa',
                suspension_reason = NULL,
                failed_attempts = 0,
                locked_until = 0
            WHERE id = ?
        """, (company_id,))

    flash('La empresa fue dada de alta correctamente.')

    return redirect(url_for('administrador_empresas'))

@app.route('/administrador/postulantes')
def administrador_postulantes():

    if session.get('role') != 'admin':
        flash('No tenés permiso para acceder a esta sección.')
        return redirect(url_for('index'))

    with db() as con:

        postulantes = con.execute("""
            SELECT
                id,
                full_name,
                email,
                kind,
                career,
                CASE
                    WHEN COALESCE(cv_filename, '') != ''
                      OR COALESCE(cv_path, '') != ''
                    THEN 'Sí'
                    ELSE 'No'
                END AS cv_cargado
            FROM users
            WHERE role = 'applicant'
            ORDER BY full_name COLLATE NOCASE
        """).fetchall()

    return render_template(
        'administrador_postulantes.html',
        postulantes=postulantes
    )

@app.route('/inicio/empresa')
def inicio_empresa():

    if session.get('role') != 'company':
        return redirect(url_for('index'))

    actualizar_convocatorias_vencidas()

    company_id = session['company_id']

    with db() as con:

        total_calls = con.execute("""
            SELECT COUNT(*)
            FROM calls
            WHERE company_id = ?
              AND status = 'Vigente'
              AND (
                  expires_at IS NULL
                  OR expires_at = ''
                  OR date(expires_at) >= date('now')
              )
        """, (company_id,)).fetchone()[0]

        total_applicants = con.execute("""
            SELECT COUNT(DISTINCT a.user_id)
            FROM applications a
            JOIN calls c ON c.id = a.call_id
            WHERE c.company_id = ?
        """, (company_id,)).fetchone()[0]

        total_interviews = con.execute("""
            SELECT COUNT(*)
            FROM interviews i
            JOIN applications a ON a.id = i.application_id
            JOIN calls c ON c.id = a.call_id
            WHERE c.company_id = ?
              AND i.status = 'Programada'
        """, (company_id,)).fetchone()[0]

        calls = con.execute("""
            SELECT
                c.id,
                c.title,
                c.expires_at,
                (
                    SELECT COUNT(*)
                    FROM applications a
                    WHERE a.call_id = c.id
                ) AS applicant_count
            FROM calls c
            WHERE c.company_id = ?
              AND c.status = 'Vigente'
              AND (
                  c.expires_at IS NULL
                  OR c.expires_at = ''
                  OR date(c.expires_at) >= date('now')
              )
            ORDER BY c.expires_at ASC
            LIMIT 10
        """, (company_id,)).fetchall()

    return render_template(
        'inicio_empresa.html',
        name=session.get('name'),
        total_calls=total_calls,
        total_applicants=total_applicants,
        total_interviews=total_interviews,
        calls=calls
    )

@app.route('/empresa/mis-convocatorias')
def mis_convocatorias():

    if session.get('role') != 'company':
        return redirect(url_for('index'))

    actualizar_convocatorias_vencidas()

    company_id = session['company_id']

    with db() as con:
        calls = con.execute("""
            SELECT
                c.*,
                (
                    SELECT COUNT(*)
                    FROM applications a
                    WHERE a.call_id = c.id
                ) AS applicant_count
            FROM calls c
            WHERE c.company_id = ?
            ORDER BY c.id DESC
        """, (company_id,)).fetchall()

    return render_template(
        'mis_convocatorias.html',
        calls=calls
    )

@app.route('/empresa/convocatoria/<int:call_id>/editar', methods=['GET', 'POST'])
def editar_convocatoria(call_id):
    if session.get('role') != 'company':
        return redirect(url_for('index'))

    company_id = session['company_id']

    carreras_disponibles = [
        'Analista Funcional de Sistemas Informáticos',
        'Desarrollador de Software',
        'Soporte de Infraestructura de la Tecnología de la Información'
    ]

    modalidades_disponibles = ['Presencial', 'Remota', 'Híbrida']

    with db() as con:
        convocatoria_row = con.execute("""
            SELECT * FROM calls
            WHERE id = ? AND company_id = ?
        """, (call_id, company_id)).fetchone()

        if not convocatoria_row:
            abort(404)

        convocatoria = dict(convocatoria_row)

        carreras_actuales = con.execute("""
            SELECT career_name FROM call_careers
            WHERE call_id = ?
        """, (call_id,)).fetchall()

        carreras_actuales = [r['career_name'] for r in carreras_actuales]

        if request.method == 'POST':
            title = request.form.get('title', '').strip()
            call_type = request.form.get('call_type', '').strip()
            location = request.form.get('location', '').strip()
            full_notice = request.form.get('full_notice', '').strip()
            modality = request.form.get('modality', '').strip()
            start_date = request.form.get('start_date', '').strip()
            expires_at = request.form.get('expires_at', '').strip()
            careers = request.form.getlist('careers')

            convocatoria['title'] = title
            convocatoria['call_type'] = call_type
            convocatoria['location'] = location
            convocatoria['description'] = full_notice
            convocatoria['modality'] = modality
            convocatoria['start_date'] = start_date
            convocatoria['expires_at'] = expires_at
            carreras_actuales = careers

            if not title or not location or not full_notice:
                flash('Completá el título, la ubicación y el aviso completo.')

            elif call_type not in ('Laboral', 'Docente'):
                flash('Seleccioná un tipo de convocatoria válido.')

            elif modality not in modalidades_disponibles:
                flash('Seleccioná una modalidad válida.')

            elif not careers:
                flash('Seleccioná al menos una carrera relacionada.')

            elif any(c not in carreras_disponibles for c in careers):
                flash('Seleccioná carreras válidas.')

            elif start_date and expires_at and expires_at < start_date:
                flash('La fecha de cierre no puede ser anterior a la fecha de inicio.')

            else:
                con.execute("""
                    UPDATE calls
                    SET title = ?,
                        call_type = ?,
                        career = ?,
                        subject = ?,
                        description = ?,
                        position = ?,
                        location = ?,
                        modality = ?,
                        start_date = ?,
                        expires_at = ?
                    WHERE id = ? AND company_id = ?
                """, (
                    title,
                    call_type,
                    ', '.join(careers),
                    title if call_type == 'Docente' else None,
                    full_notice,
                    title,
                    location,
                    modality,
                    start_date or None,
                    expires_at or None,
                    call_id,
                    company_id
                ))

                con.execute(
                    "DELETE FROM call_careers WHERE call_id = ?",
                    (call_id,)
                )

                for carrera in careers:
                    con.execute("""
                        INSERT INTO call_careers (call_id, career_name)
                        VALUES (?, ?)
                    """, (call_id, carrera))

                flash('La convocatoria se actualizó correctamente.')
                return redirect(url_for('mis_convocatorias'))

    return render_template(
        'editar_convocatoria.html',
        convocatoria=convocatoria,
        carreras=carreras_disponibles,
        carreras_actuales=carreras_actuales
    )

@app.route('/empresa/convocatoria/<int:call_id>/eliminar', methods=['POST'])
def eliminar_convocatoria(call_id):
    if session.get('role') != 'company':
        abort(403)

    company_id = session['company_id']

    with db() as con:
        convocatoria = con.execute("""
            SELECT id FROM calls
            WHERE id = ? AND company_id = ?
        """, (call_id, company_id)).fetchone()

        if not convocatoria:
            abort(404)

        vinculados = con.execute("""
            SELECT COUNT(*) AS total
            FROM applications
            WHERE call_id = ?
        """, (call_id,)).fetchone()['total']

        if vinculados > 0:
            flash('No se puede eliminar esta convocatoria porque tiene postulantes o entrevistas vinculados.')
        else:
            con.execute(
                "DELETE FROM call_careers WHERE call_id = ?",
                (call_id,)
            )
            con.execute(
                "DELETE FROM calls WHERE id = ? AND company_id = ?",
                (call_id, company_id)
            )
            flash('La convocatoria se eliminó correctamente.')

    return redirect(url_for('mis_convocatorias'))

@app.route('/empresa/convocatoria/<int:call_id>/postulantes')
def postulantes_convocatoria(call_id):

    if session.get('role') != 'company':
        return redirect(url_for('index'))

    actualizar_convocatorias_vencidas()

    company_id = session['company_id']

    with db() as con:

        convocatoria = con.execute("""
            SELECT *
            FROM calls
            WHERE id = ? AND company_id = ?
        """, (call_id, company_id)).fetchone()

        if not convocatoria:
            flash('La convocatoria no existe o no pertenece a tu empresa.')
            return redirect(url_for('mis_convocatorias'))

        postulantes = con.execute("""
            SELECT
                u.id,
                u.full_name,
                u.email,
                u.kind,
                u.career,
                u.cv_filename,
                u.cv_path,
                u.cv_uploaded_at,

                a.id AS application_id,
                a.status AS application_status,
                a.created_at AS application_date,
                a.cv_filename_snapshot,
                a.cv_path_snapshot,

                CASE
                    WHEN EXISTS (
                        SELECT 1
                        FROM applications a2
                        WHERE a2.call_id = c.id
                           AND a2.status = 'Aprobado'
                    ) THEN 'Finalizada'
                    WHEN c.status = 'Cerrada' THEN 'Finalizada'
                    WHEN c.status = 'Vencida' THEN 'Vencida'
                    WHEN c.expires_at IS NOT NULL
                          AND c.expires_at != ''
                          AND date(c.expires_at) < date('now') THEN 'Vencida'
                    ELSE 'Vigente'
                END AS call_display_status

            FROM applications a
            JOIN users u ON u.id = a.user_id
            JOIN calls c ON c.id = a.call_id

            WHERE a.call_id = ?
              AND c.company_id = ?
              AND u.role = 'applicant'

            ORDER BY a.created_at DESC
        """, (call_id, company_id)).fetchall()

    return render_template(
        'postulantes_convocatoria.html',
        convocatoria=convocatoria,
        postulantes=postulantes
    )

@app.route('/empresa/convocatoria/<int:call_id>/preseleccionar/<int:user_id>', methods=['POST'])
def preseleccionar_candidato(call_id, user_id):
    if session.get('role') != 'company':
        abort(403)

    company_id = session['company_id']

    with db() as con:

        # Verificar que la convocatoria pertenezca a la empresa
        convocatoria = con.execute("""
            SELECT id
            FROM calls
            WHERE id = ? AND company_id = ?
        """, (call_id, company_id)).fetchone()

        if not convocatoria:
            abort(404)

        # Verificar que el postulante realmente se haya postulado
        postulacion = con.execute("""
            SELECT a.id, a.status
            FROM applications a
            JOIN users u ON u.id = a.user_id
            JOIN calls c ON c.id = a.call_id
            WHERE a.call_id = ?
              AND a.user_id = ?
              AND c.company_id = ?
              AND u.role = 'applicant'
        """, (call_id, user_id, company_id)).fetchone()

        if not postulacion:
            flash('Esta persona no se postuló a la convocatoria.')
            return redirect(url_for(
                'postulantes_convocatoria',
                call_id=call_id
            ))

        if postulacion['status'] == 'Preseleccionado':
            flash('Este postulante ya fue preseleccionado.')
            return redirect(url_for(
                'postulantes_convocatoria',
                call_id=call_id
            ))

        # Actualizar una postulación existente, sin crear otra
        con.execute("""
            UPDATE applications
            SET status = 'Preseleccionado'
            WHERE id = ?
        """, (postulacion['id'],))

    flash('Candidato preseleccionado correctamente.')

    return redirect(url_for(
        'postulantes_convocatoria',
        call_id=call_id
    ))

@app.route('/empresa/nueva-convocatoria', methods=['GET', 'POST'])
def nueva_convocatoria():
    if session.get('role') != 'company':
        return redirect(url_for('index'))

    carreras_disponibles = [
        'Analista Funcional de Sistemas Informáticos',
        'Desarrollador de Software',
        'Soporte de Infraestructura de la Tecnología de la Información'
    ]

    if request.method == 'POST':
        title = request.form.get('title', '').strip()
        call_type = request.form.get('call_type', '').strip()
        location = request.form.get('location', '').strip()
        full_notice = request.form.get('full_notice', '').strip()
        modality = request.form.get('modality', '').strip()
        start_date = request.form.get('start_date', '').strip()
        expires_at = request.form.get('expires_at', '').strip()
        careers = request.form.getlist('careers')

        if not title or not call_type or not location or not full_notice:
            flash('Completá el título, el tipo de convocatoria, la ubicación y el aviso completo.')
            return render_template(
                'nueva_convocatoria.html',
                carreras=carreras_disponibles
            )

        if call_type not in ('Laboral', 'Docente'):
            flash('Seleccioná un tipo de convocatoria válido.')
            return render_template(
                'nueva_convocatoria.html',
                carreras=carreras_disponibles
            )

        if not careers:
            flash('Seleccioná al menos una carrera relacionada.')
            return render_template(
                'nueva_convocatoria.html',
                carreras=carreras_disponibles
            )

        if any(carrera not in carreras_disponibles for carrera in careers):
            flash('Seleccioná carreras válidas.')
            return render_template(
                'nueva_convocatoria.html',
                carreras=carreras_disponibles
            )

        if start_date and expires_at and expires_at < start_date:
            flash('La fecha de cierre no puede ser anterior a la fecha de inicio.')
            return render_template(
                'nueva_convocatoria.html',
                carreras=carreras_disponibles
            )

        company_id = session['company_id']

        with db() as con:
            cursor = con.execute("""
                INSERT INTO calls (
                    company_id,
                    title,
                    call_type,
                    career,
                    subject,
                    description,
                    requirements,
                    modality,
                    period,
                    published_at,
                    expires_at,
                    status,
                    location,
                    position,
                    start_date,
                    external_link
                )
                VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                    'Vigente', ?, ?, ?, ?
                )
            """, (
                company_id,
                title,
                call_type,
                ', '.join(careers),
                title if call_type == 'Docente' else None,
                full_notice,
                None,
                modality or None,
                None,
                datetime.now().strftime('%Y-%m-%d'),
                expires_at or None,
                location,
                title,
                start_date or None,
                None
            ))

            call_id = cursor.lastrowid

            for carrera in careers:
                con.execute("""
                    INSERT INTO call_careers (call_id, career_name)
                    VALUES (?, ?)
                """, (call_id, carrera))

        flash('El aviso se publicó correctamente.')
        return redirect(url_for('mis_convocatorias'))

    return render_template(
        'nueva_convocatoria.html',
        carreras=carreras_disponibles
    )

@app.route('/inicio/postulante')
def inicio_postulante():
    if not applicant_required():
        return redirect(url_for('login_postulantes'))
    uid = session['user_id']
    with db() as con:
        active = con.execute("""
            SELECT COUNT(*)
            FROM applications a
            JOIN calls c ON c.id = a.call_id
            WHERE a.user_id = ?
                AND a.status IN ('Postulado', 'Entrevista programada')
                AND c.status = 'Vigente'
                AND (
                    c.expires_at IS NULL
                    OR c.expires_at = ''
                    OR date(c.expires_at) >= date('now')
                )
        """, (uid,)).fetchone()[0]
        
        interviews_count = con.execute("""SELECT COUNT(*) FROM interviews i
            JOIN applications a ON a.id=i.application_id
            WHERE a.user_id=? AND i.status='Programada'""", (uid,)).fetchone()[0]
        results = con.execute("""SELECT COUNT(*) FROM applications
            WHERE user_id=? AND status IN ('Aprobado','No aprobado')""", (uid,)).fetchone()[0]
        upcoming = con.execute("""SELECT i.*, c.title, co.company_name
            FROM interviews i JOIN applications a ON a.id=i.application_id
            JOIN calls c ON c.id=a.call_id JOIN companies co ON co.id=c.company_id
            WHERE a.user_id=? AND i.status='Programada' AND datetime(i.date_time)>=datetime('now')
            ORDER BY datetime(i.date_time) LIMIT 5""", (uid,)).fetchall()
        recent = con.execute("""SELECT a.*, c.title, co.company_name
            FROM applications a JOIN calls c ON c.id=a.call_id
            JOIN companies co ON co.id=c.company_id
            WHERE a.user_id=? ORDER BY a.created_at DESC LIMIT 5""", (uid,)).fetchall()
    return render_template('inicio_postulante.html', name=session.get('name'),
        active_applications=active, scheduled_interviews=interviews_count,
        available_results=results, upcoming_interviews=upcoming,
        recent_applications=recent)

@app.route('/postulaciones')
def postulaciones():
    if not applicant_required():
        return redirect(url_for('login_postulantes'))
    
    actualizar_convocatorias_vencidas()

    uid = session['user_id']

    search = request.args.get('q', '').strip()
    requested_career = request.args.get('career', '').strip()

    with db() as con:
        sql = """
            SELECT c.*, co.company_name,
                CASE
                    WHEN EXISTS (
                        SELECT 1
                        FROM applications a2
                        WHERE a2.call_id = c.id
                          AND a2.status = 'Aprobado'
                    ) THEN 'Finalizada'
                    WHEN c.status = 'Cerrada' THEN 'Finalizada'
                    WHEN c.status = 'Vencida' THEN 'Vencida'
                    ELSE 'Vigente'
                END AS call_display_status

            FROM calls c

            JOIN companies co ON co.id = c.company_id

            LEFT JOIN applications a
                ON a.call_id = c.id
                AND a.user_id = ?

            WHERE c.status = 'Vigente'
              AND (
                  c.expires_at IS NULL
                  OR c.expires_at = ''
                  OR date(c.expires_at) >= date('now')
              )
        """

        params = [uid]

        if search:
            sql += """
                AND (
                    c.title LIKE ?
                    OR co.company_name LIKE ?
                    OR c.position LIKE ?
                )
            """
            params.extend([
                f'%{search}%',
                f'%{search}%',
                f'%{search}%'
            ])

        if requested_career and requested_career in CAREERS:
            sql += """
                AND (
                    EXISTS (
                        SELECT 1
                        FROM call_careers cc
                        WHERE cc.call_id = c.id
                          AND cc.career_name = ?
                    )
                    OR c.career LIKE ?
                )
            """
            params.extend([
                requested_career,
                f'%{requested_career}%'
            ])

        sql += " ORDER BY c.published_at DESC, c.id DESC"

        rows = con.execute(sql, params).fetchall()

    return render_template(
        'postulaciones.html',
        calls=rows,
        careers=CAREERS,
        search=search,
        selected_career=requested_career
    )

@app.route('/postulacion/<int:call_id>', methods=['GET', 'POST'])
def detalle_postulacion(call_id):
    if not applicant_required():
        return redirect(url_for('login_postulantes'))

    uid = session['user_id']

    with db() as con:
        call = con.execute("""
            SELECT c.*, co.company_name,
                   COALESCE(NULLIF(c.location, ''), 'Ubicación no indicada') AS display_location
            FROM calls c
            JOIN companies co ON co.id = c.company_id
            WHERE c.id = ?
              AND c.status = 'Vigente'
              AND (
                  c.expires_at IS NULL
                  OR c.expires_at = ''
                  OR date(c.expires_at) >= date('now')
              )
        """, (call_id,)).fetchone()

        if not call:
            abort(404)

        cv = con.execute("""
            SELECT cv_filename, cv_path, cv_uploaded_at
            FROM users
            WHERE id = ? AND role = 'applicant'
        """, (uid,)).fetchone()

        existing_application = con.execute("""
            SELECT id
            FROM applications
            WHERE user_id = ? AND call_id = ?
        """, (uid, call_id)).fetchone()

        if request.method == 'POST':

            if existing_application:
                flash('Ya te postulaste a esta convocatoria.')
                return redirect(url_for(
                    'detalle_postulacion',
                    call_id=call_id
                ))

            if not cv or not cv['cv_path']:
                flash('Antes de postularte, tenés que cargar tu CV en la sección Mi CV.')
                return redirect(url_for('mi_cv'))

            cv_full_path = os.path.join(CV_DIR, cv['cv_path'])

            if not os.path.isfile(cv_full_path):
                flash('No encontramos tu archivo de CV. Volvé a cargarlo desde Mi CV.')
                return redirect(url_for('mi_cv'))

            # Crear una copia del CV para conservar el documento presentado
            os.makedirs(CV_DIR, exist_ok=True)

            safe_filename = secure_filename(cv['cv_filename'] or 'curriculum.pdf')
            snapshot_filename = (
                f"postulacion_{uid}_{call_id}_{int(time.time())}_{safe_filename}"
            )

            snapshot_path = os.path.join(CV_DIR, snapshot_filename)

            try:
                shutil.copy2(cv_full_path, snapshot_path)

                cursor = con.execute("""
                    INSERT INTO applications (
                        user_id,
                        call_id,
                        status,
                        cv_path_snapshot,
                        cv_filename_snapshot
                    )
                    VALUES (?, ?, 'Postulado', ?, ?)
                """, (
                    uid,
                    call_id,
                    snapshot_filename,
                    safe_filename
                ))

            except Exception:
                if os.path.isfile(snapshot_path):
                    os.remove(snapshot_path)
                raise

            flash('¡Tu postulación se realizó correctamente!')
            return redirect(url_for(
                'detalle_postulacion',
                call_id=call_id
            ))

    return render_template(
        'detalle_postulacion.html',
        call=call,
        cv=cv,
        already_applied=existing_application is not None
    )

@app.route('/mi-cv', methods=['GET', 'POST'])
def mi_cv():

    if not applicant_required():
        return redirect(url_for('login_postulantes'))
    with db() as con:
        current = con.execute('SELECT cv_filename, cv_path, cv_uploaded_at FROM users WHERE id=?',
                              (session['user_id'],)).fetchone()
        if request.method == 'POST':
            uploaded = request.files.get('cv')
            confirm = request.form.get('confirm_replace') == 'yes'
            if not uploaded or not uploaded.filename:
                flash('Seleccioná un archivo PDF.')
            elif not uploaded.filename.lower().endswith('.pdf'):
                flash('El archivo debe tener formato PDF.')
            else:
                uploaded.stream.seek(0, os.SEEK_END)
                size = uploaded.stream.tell()
                uploaded.stream.seek(0)
                if size > MAX_CV_SIZE:
                    flash('El CV no puede superar los 5 MB.')
                elif current and current['cv_path'] and not confirm:
                    flash('Marcá la confirmación para reemplazar tu CV vigente.')
                else:
                    safe_name = secure_filename(uploaded.filename)
                    stored_name = f"postulante_{session['user_id']}_{int(time.time())}_{safe_name}"
                    uploaded.save(os.path.join(CV_DIR, stored_name))
                    con.execute('UPDATE users SET cv_filename=?, cv_path=?, cv_uploaded_at=? WHERE id=?',
                                (safe_name, stored_name, datetime.now().strftime('%d/%m/%Y %H:%M'),
                                 session['user_id']))
                    if current and current['cv_path']:
                        old_file = os.path.join(CV_DIR, current['cv_path'])
                        if os.path.isfile(old_file):
                            try:
                                os.remove(old_file)
                            except OSError:
                                pass
                    flash('CV cargado correctamente.' if not (current and current['cv_path']) else 'CV reemplazado correctamente.')
                    return redirect(url_for('mi_cv'))
        current = con.execute('SELECT cv_filename, cv_path, cv_uploaded_at FROM users WHERE id=?',
                              (session['user_id'],)).fetchone()
    size_text = None
    if current and current['cv_path']:
        full_path = os.path.join(CV_DIR, current['cv_path'])
        if os.path.isfile(full_path):
            size_text = f'{os.path.getsize(full_path) / 1024:.0f} KB'
    return render_template('mi_cv.html', cv=current, size_text=size_text)

@app.route('/administrador/postulante/<int:user_id>/cv')
def administrador_ver_cv(user_id):

    if session.get('role') != 'admin':
        flash('No tenés permiso para visualizar este CV.')
        return redirect(url_for('index'))

    with db() as con:
        postulante = con.execute("""
            SELECT full_name, cv_path
            FROM users
            WHERE id = ? AND role = 'applicant'
        """, (user_id,)).fetchone()

    if not postulante or not postulante['cv_path']:
        flash('Este postulante no tiene un CV cargado.')
        return redirect(url_for('administrador_postulantes'))

    archivo = os.path.basename(postulante['cv_path'])

    if not archivo.lower().endswith('.pdf'):
        flash('El archivo del CV no tiene un formato válido.')
        return redirect(url_for('administrador_postulantes'))

    ruta_completa = os.path.join(CV_DIR, archivo)

    if not os.path.isfile(ruta_completa):
        flash('No se encontró el archivo del CV.')
        return redirect(url_for('administrador_postulantes'))

    return send_from_directory(
        CV_DIR,
        archivo,
        as_attachment=False,
        download_name=postulante['full_name'] + '_CV.pdf'
    )

@app.route('/mi-cv/eliminar', methods=['POST'])
def eliminar_cv():
    if not applicant_required():
        return redirect(url_for('login_postulantes'))

    user_id = session['user_id']
    with db() as con:
        user = con.execute(
            'SELECT cv_path FROM users WHERE id=?', (user_id,)
        ).fetchone()

        if not user or not user['cv_path']:
            flash('No tenés ningún CV cargado para eliminar.')
            return redirect(url_for('mi_cv'))

        archivo = os.path.join(CV_DIR, user['cv_path'])
        if os.path.isfile(archivo):
            try:
                os.remove(archivo)
            except OSError:
                flash('No se pudo eliminar el archivo. Intentá nuevamente.')
                return redirect(url_for('mi_cv'))

        con.execute('''
            UPDATE users
            SET cv_filename=NULL, cv_path=NULL, cv_uploaded_at=NULL
            WHERE id=?
        ''', (user_id,))
        flash('Tu CV fue eliminado correctamente.')

    return redirect(url_for('mi_cv'))


@app.route('/cv/<int:user_id>')
def ver_cv(user_id):
    if not applicant_required() or user_id != session.get('user_id'):
        abort(403)
    with db() as con:
        user = con.execute('SELECT cv_path, cv_filename FROM users WHERE id=?', (user_id,)).fetchone()
    if not user or not user['cv_path']:
        abort(404)
    return send_from_directory(CV_DIR, user['cv_path'], as_attachment=False,
                               download_name=user['cv_filename'])

@app.route('/empresa/cv/<int:user_id>/<int:call_id>')
def descargar_cv_empresa(user_id, call_id):

    if session.get('role') != 'company':
        abort(403)

    company_id = session['company_id']

    with db() as con:
        candidato = con.execute("""
            SELECT
                a.cv_path_snapshot,
                a.cv_filename_snapshot
            FROM applications a
            JOIN calls c ON c.id = a.call_id
            JOIN users u ON u.id = a.user_id
            WHERE a.user_id = ?
              AND a.call_id = ?
              AND c.company_id = ?
              AND u.role = 'applicant'
        """, (user_id, call_id, company_id)).fetchone()

    if not candidato or not candidato['cv_path_snapshot']:
        abort(404)

    archivo = os.path.join(CV_DIR, candidato['cv_path_snapshot'])

    if not os.path.isfile(archivo):
        abort(404)

    return send_from_directory(
        CV_DIR,
        candidato['cv_path_snapshot'],
        as_attachment=False,
        download_name=candidato['cv_filename_snapshot'] or 'curriculum.pdf'
    )

@app.route('/empresa/entrevistas')
def entrevistas_empresa():
    if session.get('role') != 'company':
        abort(403)

    actualizar_convocatorias_vencidas()

    company_id = session['company_id']

    with db() as con:
        entrevistas = con.execute("""
            SELECT
                i.id,
                i.date_time,
                i.modality,
                i.details,
                i.status,
                i.result,
                i.location,
                i.meeting_link,

                u.id AS user_id,
                u.full_name,
                u.email,
                u.career,

                c.id AS call_id,
                c.title AS call_title,
                c.status AS call_status,

                a.id AS application_id,
                a.status AS application_status,
                a.cv_filename_snapshot,
                a.cv_path_snapshot

            FROM interviews i
            JOIN applications a ON a.id = i.application_id
            JOIN users u ON u.id = a.user_id
            JOIN calls c ON c.id = a.call_id

            WHERE c.company_id = ?

            ORDER BY i.date_time DESC
        """, (company_id,)).fetchall()

    return render_template(
        'entrevistas_empresa.html',
        entrevistas=entrevistas
    )

@app.route('/empresa/entrevista/<int:interview_id>/resultado',
           methods=['POST'])
def resultado_entrevista(interview_id):

    if session.get('role') != 'company':
        abort(403)

    company_id = session['company_id']
    resultado = request.form.get('resultado', '').strip()

    if resultado not in ('Aprobado', 'No aprobado'):
        abort(400)

    with db() as con:

        entrevista = con.execute("""
            SELECT
                i.id,
                a.id AS application_id,
                a.status
            FROM interviews i
            JOIN applications a ON a.id = i.application_id
            JOIN calls c ON c.id = a.call_id
            WHERE i.id = ?
              AND c.company_id = ?
        """, (interview_id, company_id)).fetchone()

        if not entrevista:
            abort(404)

        if entrevista['status'] != 'Entrevista programada':
            flash('Esta postulación ya no está pendiente de evaluación.')
            return redirect(url_for('entrevistas_empresa'))

        con.execute("""
            UPDATE applications
            SET status = ?, result_at = ?
            WHERE id = ?
        """, (
            resultado,
            datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            entrevista['application_id']
        ))

    flash(
        'El postulante fue aprobado correctamente.'
        if resultado == 'Aprobado'
        else 'El postulante fue marcado como no aprobado.'
    )

    return redirect(url_for('entrevistas_empresa'))

@app.route('/empresa/convocatoria/<int:call_id>/entrevista/<int:user_id>',
           methods=['GET', 'POST'])
def programar_entrevista(call_id, user_id):

    if session.get('role') != 'company':
        abort(403)

    company_id = session['company_id']

    with db() as con:

        postulante = con.execute("""
            SELECT
                a.id AS application_id,
                a.status,
                a.cv_filename_snapshot,
                a.cv_path_snapshot,
                u.full_name,
                u.email,
                u.cv_filename,
                u.cv_path,
                c.title AS call_title
            FROM applications a
            JOIN users u ON u.id = a.user_id
            JOIN calls c ON c.id = a.call_id
            WHERE a.call_id = ?
              AND a.user_id = ?
              AND c.company_id = ?
              AND u.role = 'applicant'
        """, (call_id, user_id, company_id)).fetchone()

        if not postulante:
            abort(404)

        # Recuperar el CV actual si la postulación todavía no tiene una copia
        if not postulante['cv_path_snapshot'] and postulante['cv_path']:

            archivo_original = os.path.join(CV_DIR, postulante['cv_path'])

            if os.path.isfile(archivo_original):

                nombre = secure_filename(
                    postulante['cv_filename'] or 'curriculum.pdf'
                )

                copia = (
                    f"postulacion_{user_id}_{call_id}_{int(time.time())}_{nombre}"
                )

                shutil.copy2(
                    archivo_original,
                    os.path.join(CV_DIR, copia)
                )

                con.execute("""
                    UPDATE applications
                    SET cv_path_snapshot = ?,
                        cv_filename_snapshot = ?
                    WHERE id = ?
                """, (
                    copia,
                    nombre,
                    postulante['application_id']
                ))

                postulante = dict(postulante)
                postulante['cv_path_snapshot'] = copia
                postulante['cv_filename_snapshot'] = nombre

        if postulante['status'] != 'Postulado':
            flash('Esta postulación no está disponible para programar una entrevista.')
            return redirect(url_for(
                'postulantes_convocatoria',
                call_id=call_id
            ))

        if request.method == 'POST':

            fecha = request.form.get('fecha', '').strip()
            hora = request.form.get('hora', '').strip()
            modalidad = request.form.get('modality', '').strip()
            details = request.form.get('details', '').strip()

            if not fecha or not hora:
                flash('Completá la fecha y el horario de la entrevista.')

            elif modalidad not in ('Presencial', 'Virtual'):
                flash('Seleccioná una modalidad válida.')

            else:
                try:
                    fecha_hora = datetime.strptime(
                        f'{fecha} {hora}',
                        '%Y-%m-%d %H:%M'
                    )

                    if fecha_hora <= datetime.now():
                        flash('La entrevista debe programarse para una fecha y horario futuros.')

                    else:
                        con.execute("""
                            INSERT INTO interviews (
                                application_id,
                                date_time,
                                modality,
                                details,
                                status,
                                location,
                                meeting_link
                            )
                            VALUES (?, ?, ?, ?, 'Programada', NULL, NULL)
                        """, (
                            postulante['application_id'],
                            fecha_hora.strftime('%Y-%m-%d %H:%M'),
                            modalidad,
                            details
                        ))

                        con.execute("""
                            UPDATE applications
                            SET status = 'Entrevista programada'
                            WHERE id = ?
                        """, (postulante['application_id'],))

                        flash('La entrevista fue programada correctamente.')

                        return redirect(url_for('entrevistas_empresa'))

                except ValueError:
                    flash('La fecha o el horario ingresados no son válidos.')

    return render_template(
        'programar_entrevista.html',
        postulante=postulante
    )

@app.route('/salir')
def salir():
    session.clear()
    return redirect(url_for('index'))

@app.errorhandler(413)
def archivo_demasiado_grande(error):
    flash('El archivo supera el tamaño permitido de 5 MB.')
    return redirect(url_for('mi_cv'))

if __name__ == '__main__':
    init_db()
    app.run(debug=True)