/**
 * index.js —— dsh-chemclaw 的 host 半。
 *
 * 这个 bundle 的三件东西都由 cordis.patch.yml 声明：
 *   - chemclaw-mcp        : @deepseek-ai/dsh-mcp-client，起 python/server.py（stdio）
 *   - chemclaw-board      : 本包自身，提供浏览器半（lib/client.js，分子画板）
 *   - chemclaw-skills     : @deepseek-ai/dsh-skill-filesystem，指向 skills/
 *
 * host 半故意保持为空：Loader 会按 cordis.patch.yml 里的行 mount 这个包，
 * 所以 apply 必须存在，但不需要做任何事。
 */
export function apply() {}
