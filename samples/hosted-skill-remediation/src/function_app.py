"""Queue handlers demonstrating smart retry and explicit HostedSkill calls."""

import azure.functions as func
from queue_work_item import process_work_item_body, CustomError
from support_ticket import (
    build_triage_prompt,
    parse_ticket,
    parse_triage,
    provided_triage,
    route_ticket,
)

from azure_functions_agents import HostedSkill, HostedSkillFunctionApp
from azure_functions_agents._logger import logger

app = HostedSkillFunctionApp()


# Hosted Skill Binding scenario for triaging support tickets
@app.queue_trigger(arg_name="message",
                   queue_name="support-tickets",
                   connection="AzureWebJobsStorage")
@app.hosted_skill(arg_name="skill", agent_name="ticket_triage")
async def triage_support_ticket(message: func.QueueMessage, skill: HostedSkill) -> None:
    ticket = parse_ticket(message.get_body())
    triage = provided_triage(ticket)
    if triage is None:
        result = await skill.run(build_triage_prompt(ticket))
        triage = parse_triage(result.content)
    logger.info("Support ticket triaged: %s", route_ticket(ticket, triage).model_dump_json())


# Smart Retry scenario for processing recovery work items
@app.queue_trigger(arg_name="message",
                   queue_name="recovery-work-items",
                   connection="AzureWebJobsStorage")
@app.smart_retry(max_retries=3)
async def process_work_item(message: func.QueueMessage) -> None:
    logger.info("Processing queue work item: body=%s", message.get_body())
    try:
        # Expect JSON input and compute the sum
        result = process_work_item_body(message.get_body())
        logger.info("Queue work item processed: total=%s", result)
    except CustomError as e:
        # Known error - apply deterministic handling
        logger.error("Failed to process queue work item: %s", e)


# Smart Retry scenario with audit-only mode for handling bad packages
@app.queue_trigger(arg_name="message",
                   queue_name="bad-package",
                   connection="AzureWebJobsStorage")
@app.smart_retry(audit_only=True)
async def module_not_found(message: func.QueueMessage) -> None:
    logger.info("Processing queue work item: body=%s", message.get_body())

    import queueprocessingpackage
    result = queueprocessingpackage.process_message(message.get_body())
    logger.info("Queue work item processed: total=%s", result)
