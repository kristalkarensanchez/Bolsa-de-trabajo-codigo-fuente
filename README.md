# DESARROLLO DE UNA PLATAFORMA WEB DE GESTIÓN DE CONVOCATORIAS LABORALES

## Descripción

Este proyecto es una plataforma web diseñada para gestionar convocatorias laborales, facilitando la administración de usuarios, empresas, postulantes, carreras, materias y resultados asociados.

---

## Estructura del proyecto

- `app.py` : Archivo principal de la aplicación backend.
- `requirements.txt` : Lista de dependencias y librerías necesarias.
- `.gitignore` : Archivos y carpetas excluidos del repositorio.
- `README.md` : Documentación del proyecto.
- `static/` : Archivos estáticos (CSS, JavaScript, imágenes).
  - `CSS/`
  - `JS/`
  - `img/`
- `templates/` : Plantillas HTML para la interfaz de usuario.
- `instance/` : Archivo de base de datos y configuración local.
  - `Database.db`
- `docs/` : Documentación adicional.
- `capturas/` : Capturas de pantalla del proyecto.

---

## Requisitos

- Python 3.x
- Framework Flask
- Base de datos MySQL (u otro según configuración)
- Dependencias listadas en `requirements.txt`

---

## Instalación

1. Clonar el repositorio:

```bash
git clone https://github.com/tu_usuario/Bolsa-de-trabajo-terciario-urquiza.git
cd Bolsa-de-trabajo-terciario-urquiza
```
2. Crear y activar un entorno virtual (opcional pero recomendado):
```bash
python -m venv venv
# Windows:
venv\Scripts\activate
# Linux/Mac:
source venv/bin/activate
```
3. Instalar dependencias:
```bash
pip install -r requirements.txt
```
## Uso
1. Configurar la base de datos (editar configuración en app.py o archivo de configuración).
2. Ejecutar la aplicación:
```bash
python app.py
```
Abrir el navegador en http://localhost:5000 para acceder a la plataforma.
## Funcionalidades principales
- Gestión de usuarios, empresas y postulantes.
- Administración de carreras y materias.
- Publicación y administración de convocatorias laborales.
- Visualización de resultados y reportes.
- Panel de administración con acceso diferenciado.

## Contribuciones
Las contribuciones son bienvenidas. Por favor abre un issue o un pull request para sugerir mejoras o correcciones.

## Licencia
Este proyecto está bajo la licencia MIT. Consulta el archivo LICENSE para más detalles.

## Contacto
Para dudas o soporte, contacta a kristalkarensanchez@gmail.com 
