function doPost(e) {
  try {
    // Parse the JSON data from the request
    var data = JSON.parse(e.postData.contents);
    
    // Extract email details
    var to = data.to;
    var subject = data.subject;
    var body = data.body;
    
    // Send the email
    GmailApp.sendEmail(to, subject, '', {htmlBody: body});
    
    // Return success response
    return ContentService.createTextOutput(JSON.stringify({
      'status': 'success',
      'message': 'Email enviado com sucesso!'
    })).setMimeType(ContentService.MimeType.JSON);
    
  } catch(error) {
    // Return error response
    return ContentService.createTextOutput(JSON.stringify({
      'status': 'error',
      'message': error.toString()
    })).setMimeType(ContentService.MimeType.JSON);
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
