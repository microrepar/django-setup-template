/**
 * Envio de e-mail via Gmail (MailApp) para o backend Python do projeto.
 * Contrato do POST: JSON {to, subject, body, [cc], [bcc], token}.
 * O token é comparado com a propriedade TOKEN dos Script Properties —
 * definida no editor do Apps Script, nunca no código (este arquivo é
 * versionado). Sem a comparação, quem descobrir a URL do /exec envia
 * e-mail pela conta Google que hospeda o script.
 */

var PROPRIEDADE_TOKEN = 'TOKEN';

function doPost(e) {
  try {
    // Parse the JSON data from the request
    var data = JSON.parse(e.postData.contents);

    var erro = validarRequisicao(data);
    if (erro) {
      return respostaErro(erro);
    }

    // Send the email — body é HTML (alternativa HTML da mensagem no Django);
    // cc/bcc só entram quando o payload traz (o backend omite quando vazio).
    var opcoes = {htmlBody: data.body};
    if (data.cc) {
      opcoes.cc = data.cc;
    }
    if (data.bcc) {
      opcoes.bcc = data.bcc;
    }
    GmailApp.sendEmail(data.to, data.subject, '', opcoes);

    // Return success response
    return ContentService.createTextOutput(JSON.stringify({
      'status': 'success',
      'message': 'Email enviado com sucesso!'
    })).setMimeType(ContentService.MimeType.JSON);

  } catch(error) {
    return respostaErro(error.toString());
  }
}

function doGet(e) {
  var enviosRestantes = MailApp.getRemainingDailyQuota();
  return ContentService.createTextOutput(JSON.stringify({
    'status': 'success',
    'message': 'API está funcionando! "Você ainda pode enviar para "' + enviosRestantes + '" destinatários hoje."',
    'rateLimit': enviosRestantes
  })).setMimeType(ContentService.MimeType.JSON);
}

function validarRequisicao(data) {
  // Sem token configurado, recusa tudo: melhor falhar fechado (ninguém
  // envia) do que funcionar aberto (qualquer um com a URL envia).
  var tokenEsperado = PropertiesService.getScriptProperties().getProperty(PROPRIEDADE_TOKEN);
  if (!tokenEsperado) {
    return 'propriedade TOKEN nao configurada nos Script Properties do projeto';
  }
  if (!data.token || data.token !== tokenEsperado) {
    return 'unauthorized';
  }
  if (!data.to || !data.subject || !data.body) {
    return 'campos obrigatorios ausentes (to, subject, body)';
  }
  return null;
}

function respostaErro(mensagem) {
  // A chave lida pelo backend Python é "error" (shared.email_backends):
  // sem ela, a recusa viraria sucesso silencioso no Django.
  return ContentService.createTextOutput(JSON.stringify({
    'status': 'error',
    'error': mensagem
  })).setMimeType(ContentService.MimeType.JSON);
}
