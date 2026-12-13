import nodemailer from 'nodemailer'

function logSmtpError(operation, error, config) {
  console.error('[mail] Error SMTP', {
    operation,
    host: config.emailHost,
    port: config.emailPort,
    code: error?.code || error?.responseCode || 'UNKNOWN',
    command: error?.command,
    message: error?.message || 'Error SMTP sin detalle',
  })
}

export function renderCompanyApprovalEmail(message) {
  const {
    to,
    companyName,
    loginUrl,
    agreementStartDate,
    agreementEndDate,
    status,
    referenceDate,
    timezone,
  } = message
  const states = {
    none: 'Sin convenio activo con la UAS.',
    active: 'Tu convenio con la UAS está activo.',
    expired: 'Tu convenio con la UAS ya venció.',
    upcoming: 'Tu convenio con la UAS aún no inicia.',
  }

  const period =
    agreementStartDate && agreementEndDate
      ? `\nFecha inicial: ${agreementStartDate}\nFecha final: ${agreementEndDate}\n`
      : ''
  const guidance =
    status === 'active'
      ? ''
      : '\nLos estudiantes que se postulen podrán proporcionarte más información sobre el proceso de convenio.\n'
  return {
    to,
    subject: 'Tu empresa fue aceptada — Bolsa Prácticas',
    text: `Hola, ${companyName}.\n\nTu cuenta empresarial ha sido aceptada. Ya puedes acceder al panel y administrar tus convocatorias.\n\n${states[status]}${period}${guidance}\nInformación del convenio al ${referenceDate} (${timezone}).\n\nInicia sesión: ${loginUrl}`,
  }
}

export function createMailer(config) {
  const transport = nodemailer.createTransport({
    host: config.emailHost,
    port: config.emailPort,
    secure: config.emailPort === 465,
    auth: {
      user: config.emailUser,
      pass: config.emailPassword?.replaceAll(' ', ''),
    },
    connectionTimeout: 15000,
    socketTimeout: 20000,
  })
  async function sendMail(operation, message) {
    try {
      const result = await transport.sendMail(message)
      console.info('[mail] Correo aceptado por SMTP', { operation, messageId: result.messageId })
      return result
    } catch (error) {
      logSmtpError(operation, error, config)
      throw error
    }
  }
  return {
    async verify() {
      try {
        await transport.verify()
        console.info('[mail] Conexi?n SMTP verificada', { host: config.emailHost, port: config.emailPort })
      } catch (error) {
        logSmtpError('verify', error, config)
        throw error
      }
    },
    async sendCompanyApproval(message) {
      if (!config.emailUser || !config.emailPassword)
        throw new Error('SMTP_NOT_CONFIGURED')
      await sendMail('sendCompanyApproval', {
        ...renderCompanyApprovalEmail(message),
        from: { name: 'Bolsa Prácticas', address: config.emailUser },
      })
    },

    async sendVerification({ to, url }) {
      if (!config.emailUser || !config.emailPassword)
        throw new Error('SMTP_NOT_CONFIGURED')
      await sendMail('sendCompanyApproval', {
        from: { name: 'Bolsa Prácticas', address: config.emailUser },
        to,
        subject: 'Verifica tu correo — Bolsa Prácticas',
        text: `Confirma tu correo para continuar en Bolsa Prácticas:\n\n${url}\n\nEl enlace vence en 24 horas. Si no solicitaste esta cuenta, ignora este mensaje.`,
      })
    },
  }
}
