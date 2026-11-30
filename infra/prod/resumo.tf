# Resumo diario por e-mail (`radar resumo enviar`): dias uteis 09:40 de Brasilia, depois do
# `radar analisar` das 09:00, para os editais novos ja chegarem com veredito.
#
# Mesma familia e rede do coletor (como a analise), com override de comando, role e variaveis.
# Os e-mails nunca ficam no repositorio (ele e publico): vem do terraform.tfvars (nao
# versionado), como o remetente do login (auth.tf). O SES fica no sandbox: so envia para
# identidades verificadas, e a precondicao abaixo recusa destinatario fora delas.
#
# Desligado por padrao (`resumo_agendado = false`): o controlador liga depois de conferir um
# `radar resumo enviar --dry-run` manual. Falha = exitCode != 0 (regra radar-coletor-falhou);
# a CLI nunca imprime "resultado:" (o log group e o do coletor). Sem metrica nova: log
# estruturado `resumo_enviado`.

locals {
  # Sem lista propria, o resumo vai para quem tem acesso ao radar.
  emails_resumo = (length(var.emails_resumo) > 0
    ? [for e in var.emails_resumo : lower(e)]
  : sort(tolist(local.emails_com_acesso)))
}

# ---------- Role da task do resumo: so enviar pelo SES, com as identidades do radar ----------

data "aws_iam_policy_document" "resumo_task" {
  # SESv2 SendEmail (conteudo Raw, para o anexo .ics). No sandbox a autorizacao vale para a
  # identidade do remetente e a dos destinatarios: as identidades de auth.tf, nenhum curinga.
  statement {
    sid       = "EnviarResumo"
    actions   = ["ses:SendEmail", "ses:SendRawEmail"]
    resources = [for i in aws_sesv2_email_identity.email : i.arn]

    # So o remetente do radar no From: a role nao se passa por um usuario.
    condition {
      test     = "StringEquals"
      variable = "ses:FromAddress"
      values   = [local.email_remetente]
    }
  }
}

resource "aws_iam_role" "resumo_task" {
  name               = "radar-resumo-task"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_assume.json
}

resource "aws_iam_role_policy" "resumo_task" {
  name   = "enviar-resumo"
  role   = aws_iam_role.resumo_task.id
  policy = data.aws_iam_policy_document.resumo_task.json
}

# ---------- Agenda: dias uteis 09:40 ----------

resource "aws_scheduler_schedule" "resumo_diario" {
  name                         = "radar-resumo-diario"
  state                        = var.resumo_agendado ? "ENABLED" : "DISABLED"
  schedule_expression          = "cron(40 9 ? * MON-FRI *)"
  schedule_expression_timezone = "America/Sao_Paulo"

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = "arn:aws:scheduler:::aws-sdk:ecs:runTask"
    role_arn = aws_iam_role.scheduler_coletor.arn

    input = jsonencode({
      Cluster         = aws_ecs_cluster.radar.arn
      TaskDefinition  = local.familia_coletor
      LaunchType      = "FARGATE"
      PlatformVersion = "LATEST"
      Count           = 1
      NetworkConfiguration = {
        AwsvpcConfiguration = {
          Subnets        = data.aws_subnets.padrao.ids
          SecurityGroups = [aws_security_group.coletor.id]
          AssignPublicIp = "ENABLED"
        }
      }
      Overrides = {
        TaskRoleArn = aws_iam_role.resumo_task.arn
        ContainerOverrides = [{
          Name    = "coletor"
          Command = ["resumo", "enviar"]
          Environment = [
            { Name = "RADAR_CONFIG_IA", Value = "/app/config/ia.toml" },
            { Name = "RADAR_RESUMO_REMETENTE", Value = local.email_remetente },
            { Name = "RADAR_RESUMO_DESTINATARIOS", Value = join(",", local.emails_resumo) },
            { Name = "RADAR_URL_PAINEL", Value = "https://${aws_cloudfront_distribution.site.domain_name}" },
          ]
        }]
      }
    })

    # Uma tentativa so: a trava `resumo_enviado` impede o envio duplo, mas reenviar um resumo
    # que falhou no SES fica para a execucao manual.
    retry_policy {
      maximum_retry_attempts       = 0
      maximum_event_age_in_seconds = 3600
    }
  }

  lifecycle {
    # Ligado sem ninguem para receber: falha no plan, nao as 09:40.
    precondition {
      condition     = !var.resumo_agendado || length(local.emails_resumo) > 0
      error_message = "resumo_agendado = true exige emails_resumo ou emails_com_acesso nao vazio."
    }

    precondition {
      condition     = alltrue([for e in local.emails_resumo : contains(tolist(local.identidades_ses), e)])
      error_message = "emails_resumo precisa estar entre as identidades SES (emails_com_acesso ou email_remetente): o SES esta no sandbox."
    }
  }
}
