# Política de seguridad

## Versiones con soporte
| Versión | Soporte |
|---|---|
| 3.x | ✅ |
| < 3.0 | ❌ (guardaba contraseñas en Base64 en macOS/Linux; actualiza) |

## Informar de una vulnerabilidad
**No abras una incidencia pública.** Usa *Security › Report a vulnerability* en este repositorio (aviso privado de GitHub). Incluye los pasos para reproducirla y su impacto. Intentaremos responder en un plazo de 7 días.

## Cómo protege JARVIS tus datos
- Las contraseñas de Moodle y del correo se guardan en el llavero del sistema mediante `keyring`. Solo si no hay ninguno disponible se usa un archivo local con permisos `600`.
- La interfaz nunca recibe contraseñas: solo sabe si hay una guardada.
- El puente móvil exige un token aleatorio que puedes rotar desde la app.
- `.gitignore` excluye la configuración, la agenda, la memoria, los contactos y el token.
