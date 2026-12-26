"""Adapters for the OASIS 0.2.5 action and CAMEL tool contracts."""


class SimulationActionError(RuntimeError):
    """A selected agent failed to return any usable action."""


def _checked_action(perform):
    async def checked():
        # OASIS returns exceptions as values. Its step() ignores those values,
        # so a rejected request would otherwise count as a successful round.
        try:
            result = await perform()
        except Exception:
            raise SimulationActionError('角色模型请求失败') from None
        if isinstance(result, Exception) or result is None:
            raise SimulationActionError('模型没有返回有效的角色动作')
        return result
    return checked


def prepare_actions(graph, model_name):
    """Configure only the current graph. Leave other providers and tools untouched."""
    deepseek = str(model_name).rsplit('/', 1)[-1].lower().startswith('deepseek-')
    for _, agent in graph.get_agents():
        if deepseek:
            for tool in agent.action_tools:
                schema = tool.get_openai_tool_schema()
                function = schema['function']
                if function.get('strict') is True:
                    tool.set_openai_tool_schema({**schema, 'function': {**function, 'strict': False}})
        agent.perform_action_by_llm = _checked_action(agent.perform_action_by_llm)


async def seed_posts(env, posts, manual_action, create_post):
    """Submit every seed, including multiple posts assigned to the same agent."""
    actions = {}
    for post in posts:
        agent = env.agent_graph.get_agent(post.get('poster_agent_id', 0))
        if agent is None:
            raise ValueError('初始帖子找不到对应的角色')
        content = post.get('content')
        if not isinstance(content, str) or not content.strip():
            raise ValueError('初始帖子内容为空')
        actions.setdefault(agent, []).append(manual_action(
            action_type=create_post, action_args={'content': content},
        ))
    if actions:
        await env.step(actions)
    return len(posts)


def record_initial_round(db_path, names, logger, fetch, expected):
    # Log only committed actions. Resume round 1 after the last seed row.
    actions, cursor = fetch(db_path, 0, names)
    if sum(item['action_type'] == 'CREATE_POST' for item in actions) != expected:
        raise RuntimeError('初始帖子没有全部写入模拟数据库')
    if logger:
        for item in actions:
            logger.log_action(round_num=0, **item)
        logger.log_round_end(0, len(actions))
    return len(actions), cursor
