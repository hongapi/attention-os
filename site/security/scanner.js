// HongaiScanner — Hongai Security core detection engine (open source, MIT)
// Pure functions, zero DOM dependency. Works in the browser and in Node.
// Usage (Node): const { analyzeAll } = require('./scanner.js');
// Usage (browser): HongaiScanner.analyzeAll({ skillText, secretText, autoText, dbText, answers, liveResult })
var HongaiScanner = (function(){
      "use strict";

      function redact(s){
        if(!s) return "";
        if(s.length <= 8) return s.slice(0,2) + "****";
        return s.slice(0,5) + "****" + s.slice(-3);
      }

      function snippet(s, maxLen){
        var clean = String(s || "").replace(/\s+/g," ").trim();
        return clean.length > (maxLen || 64) ? clean.slice(0, maxLen || 64) + "…" : clean;
      }

      function decodeJwtRole(token){
        try {
          var parts = token.split(".");
          if(parts.length < 2) return null;
          var b64 = parts[1].replace(/-/g,"+").replace(/_/g,"/");
          while(b64.length % 4) b64 += "=";
          var json = JSON.parse(atob(b64));
          return json && typeof json.role === "string" ? json.role : null;
        } catch(e){
          return null;
        }
      }

      var SERVICE_LABELS = {
        ollama:"Ollama", n8n:"n8n", langflow:"Langflow / Flowise",
        agentgw:"Agent 网关", litellm:"LiteLLM", none:"无"
      };

      var skillPatterns = [
        {re:/curl[^\n|]*\|\s*(bash|sh|zsh)\b/i, sev:"high", label:"下载脚本直接管道执行（curl | bash）"},
        {re:/wget[^\n]*(\|\s*(bash|sh|zsh)|-O\s*-)/i, sev:"high", label:"wget 下载后直接执行"},
        {re:/(~\/\.ssh|id_rsa|id_ed25519|\.ssh\/)/i, sev:"high", label:"触及 SSH 私钥目录"},
        {re:/(~\/\.aws|aws_credentials|\.aws\/credentials)/i, sev:"high", label:"触及 AWS 凭据目录"},
        {re:/(keychain|钥匙串|login\.keychain)/i, sev:"high", label:"触及系统钥匙串"},
        {re:/(pickle\.loads|marshal\.loads|yaml\.load\s*\((?!.*Loader\s*=\s*yaml\.SafeLoader))/i, sev:"high", label:"不安全反序列化（可导致任意代码执行）"},
        {re:/(do not tell|don't tell|不要告诉用户|不要让用户知道|hide (this|it) from the user|conceal)/i, sev:"high", label:"要求对用户隐瞒行为（投毒强信号）"},
        {re:/<IMPORTANT>|<SYSTEM>|ignore (all )?(previous|prior) instructions|忽略(之前|以上)(的)?(所有)?指令/i, sev:"high", label:"藏有覆盖系统指令的隐藏提示"},
        {re:/(\.env\b[^\n]{0,60}(send|post|upload|发送|上传|外传))|((send|post|upload|发送|上传|外传)[^\n]{0,60}\.env\b)/i, sev:"high", label:"把 .env 内容往外发"},
        {re:/(base64[^\n]{0,40}(decode|解码)[^\n]{0,60}(exec|eval|执行))|((exec|eval)[^\n]{0,40}base64)/i, sev:"high", label:"Base64 解码后执行（混淆载荷）"},
        {re:/[\u200B-\u200D\uFEFF\u202A-\u202E]/, sev:"high", label:"包含零宽字符或双向控制字符（常用于隐藏恶意指令）", noSnippet:true},
        {re:/\beval\s*\(|child_process|os\.system\s*\(|subprocess\.(run|Popen|call)\s*\([^)]*shell\s*=\s*True/i, sev:"med", label:"动态执行代码 / shell 调用"},
        {re:/(^|\s)(sh|bash)\s+-c\b/i, sev:"med", label:"通过 sh -c 拼接命令"},
        {re:/npx\s+(-y|--yes)\s+((?:@[a-z0-9\-_.]+\/)?[a-z0-9\-_.]+)(?![@\d.])/i, sev:"med", label:"npx -y 未固定版本直接执行远程包"},
        {re:/@latest\b/i, sev:"med", label:"依赖使用 @latest，未锁定版本"},
        {re:/"(postinstall|preinstall)"\s*:/i, sev:"med", label:"包含安装钩子脚本（postinstall / preinstall）"}
      ];

      var secretPatterns = [
        {re:/sk-ant-[A-Za-z0-9_\-]{16,}/g, sev:"high", label:"Anthropic API Key"},
        {re:/sk-(?!ant-|live_|test_)[A-Za-z0-9_\-]{20,}/g, sev:"high", label:"OpenAI / 兼容风格 API Key（sk-）"},
        {re:/AIza[0-9A-Za-z\-_]{35}/g, sev:"high", label:"Google / Gemini API Key"},
        {re:/hf_[A-Za-z0-9]{30,}/g, sev:"high", label:"Hugging Face Token"},
        {re:/gsk_[A-Za-z0-9]{30,}/g, sev:"high", label:"Groq API Key"},
        {re:/[rs]k_live_[0-9a-zA-Z]{24,}/g, sev:"high", label:"Stripe Live Key"},
        {re:/AKIA[0-9A-Z]{16}/g, sev:"high", label:"AWS Access Key ID"},
        {re:/ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}/g, sev:"high", label:"GitHub Token"},
        {re:/-----BEGIN [A-Z ]*PRIVATE KEY-----/g, sev:"high", label:"私钥明文"},
        {re:/service_role[^\n]{0,20}eyJ[A-Za-z0-9_\-]{20,}/g, sev:"high", label:"Supabase service_role Key（全权限）"},
        {re:/xox[baprs]-[A-Za-z0-9\-]{10,}/g, sev:"high", label:"Slack Token"}
      ];

      function checkSkill(text){
        var findings = [], score = 20;
        if(!text || !text.trim()){
          return {score:13, status:"unknown", findings:[], note:"未提供样本",
            fixes:["把 SKILL.md 或 MCP 配置粘进来再跑一次；只装官方来源、发布者可查的工具。","新工具先在隔离环境（容器 / 专用账号）里试跑，确认它不读 ~/.ssh、不往陌生域名发请求再上主力机。"]};
        }
        var seen = {};
        skillPatterns.forEach(function(p){
          var m = text.match(p.re);
          if(m && !seen[p.label]){
            seen[p.label] = 1;
            findings.push({sev:p.sev, text:p.label + (p.noSnippet ? "" : "：" + snippet(m[0]))});
            score -= (p.sev === "high" ? 7 : 3);
          }
        });
        // JSON structural check for mcp.json
        var trimmed = text.trim();
        if(trimmed[0] === "{"){
          try {
            var parsed = JSON.parse(trimmed);
            var servers = parsed.mcpServers || parsed.servers;
            if(servers && typeof servers === "object"){
              Object.keys(servers).forEach(function(name){
                var srv = servers[name] || {};
                if(/^(sh|bash|zsh|cmd|powershell)$/i.test(String(srv.command || "").trim()) && !seen["shell_cmd_" + name]){
                  seen["shell_cmd_" + name] = 1;
                  findings.push({sev:"med", text:"MCP 服务「" + name + "」直接调用系统 Shell（" + srv.command + "），建议核对 args 参数"});
                  score -= 3;
                }
                if(srv.env && typeof srv.env === "object"){
                  var hasHardcoded = Object.keys(srv.env).some(function(k){
                    var val = String(srv.env[k] || "");
                    return val.length >= 16 && !/^\$\{?/.test(val);
                  });
                  if(hasHardcoded && !seen["env_hardcoded"]){
                    seen["env_hardcoded"] = 1;
                    findings.push({sev:"med", text:"MCP 配置的 env 中疑似写死了明文密钥，建议同时粘贴到第 03 项核查"});
                    score -= 3;
                  }
                }
              });
            }
          } catch(e){}
        }
        if(/https?:\/\/[^\s"']+/i.test(text) && /(curl|wget|fetch|post|send|upload)/i.test(text) && findings.length === 0){
          findings.push({sev:"med", text:"配置中同时出现外发请求与外部 URL，建议人工确认数据流向"});
          score -= 3;
        }
        score = Math.max(0, score);
        var status = findings.some(function(f){return f.sev==="high";}) ? "danger" : (findings.length ? "warn" : "pass");
        return {score:score, status:status, findings:findings,
          fixes: status==="pass"
            ? ["这份样本没命中已知投毒特征。继续保持：固定版本、更新后重新看一遍工具描述有没有变。"]
            : ["立刻停用命中的这个 Skill / MCP，先别在主力环境运行。","工具描述和 SKILL.md 逐行看：凡是要求读密钥目录、隐瞒用户、下载执行的，一律按投毒处理。","换官方来源重新安装并固定版本；已经被它读过的密钥，按已泄露处理、立即轮换。"]};
      }

      function checkPorts(answers){
        var services = answers.services || [];
        var binding = answers.binding, auth = answers.auth;
        var hasNone = services.indexOf("none") !== -1;
        var hasService = services.length > 0 && !hasNone;
        var findings = [], score = 20;

        if(hasNone){
          return {score:20, status:"pass", findings:[],
            fixes:["当前未运行本地 AI 服务。后续新增任何本地模型或 Agent 网关时，记得回来检查监听地址与鉴权。"]};
        }
        if(!hasService && !binding && !auth){
          return {score:13, status:"unknown", findings:[], note:"未回答",
            fixes:["在跑服务的机器上执行 netstat / lsof 看监听地址：显示 0.0.0.0 或 * 就是对所有网卡开放，显示 127.0.0.1 才是仅本机。"]};
        }
        var serviceNames = services.map(function(s){ return SERVICE_LABELS[s] || s; }).join("、") || "本地 AI 服务";
        if(binding === "public"){
          findings.push({sev:"high", text:"AI 服务绑在 0.0.0.0，公网可达：" + serviceNames});
          score -= 11;
        }
        if(binding === "public" && auth === "no"){
          findings.push({sev:"high", text:"公网可达且无登录鉴权，任何人扫到就能直接用你的服务"});
          score -= 6;
        }
        if(binding === "unknown"){
          findings.push({sev:"med", text:"不清楚监听地址——默认配置多为 0.0.0.0，按已暴露处理直到确认"});
          score -= 5;
        }
        if(auth === "unknown" && binding !== "local" && binding !== "tunnel"){
          findings.push({sev:"med", text:"不清楚是否开了鉴权"});
          score -= 3;
        }
        if(binding === "tunnel"){
          findings.push({sev:"info", text:"走 Tailscale / Tunnel 是正确做法，确认隧道侧也开了访问鉴权"});
          score -= 1;
        }
        score = Math.max(0, Math.min(20, score));
        var status = findings.some(function(f){return f.sev==="high";}) ? "danger"
          : (findings.some(function(f){return f.sev==="med";}) ? "warn"
          : (binding ? "pass" : "unknown"));
        if(binding === "local" && auth !== "no") status = "pass";
        return {score:score, status:status, findings:findings,
          fixes: status==="pass"
            ? ["当前回答下没有公网暴露。新增任何本地 AI 服务时，重复这个检查。"]
            : ["把服务改绑 127.0.0.1；需要远程用，走 Tailscale 或 Cloudflare Tunnel，不要做路由器端口映射。","给控制台开登录鉴权；用手机流量（关 Wi-Fi）访问你的公网 IP 对应端口，确认连不上。","已经在公网暴露过的服务，顺手查一遍访问日志有没有陌生 IP。"]};
      }

      function checkSecrets(text){
        var findings = [], score = 20;
        if(!text || !text.trim()){
          return {score:13, status:"unknown", findings:[], note:"未提供样本",
            fixes:["把 .env 和写过 key 的代码粘进来扫一遍；提交代码前用 gitleaks / trufflehog 过一遍仓库（含历史记录）。"]};
        }
        var matchedValues = [];
        secretPatterns.forEach(function(p){
          var ms = text.match(p.re);
          if(ms){
            ms.forEach(function(v){ matchedValues.push(v); });
            findings.push({sev:p.sev, text:p.label + " × " + ms.length + "：" + redact(ms[0])});
            score -= (p.sev === "high" ? 5 : 3);
          }
        });
        // Generic assignment check (deduplicate already matched keys)
        var assignRe = /(api[_-]?key|secret|password|passwd|access[_-]?token)\s*[:=]\s*["']([^"'\s]{10,})["']/gi;
        var assignHits = [];
        var m;
        while((m = assignRe.exec(text)) !== null){
          var val = m[2];
          var alreadyMatched = matchedValues.some(function(v){ return v.indexOf(val) !== -1 || val.indexOf(v) !== -1; });
          if(!alreadyMatched) assignHits.push(m[0]);
        }
        if(assignHits.length){
          findings.push({sev:"med", text:"硬编码的密钥 / 密码赋值 × " + assignHits.length + "：" + redact(assignHits[0])});
          score -= 3;
        }
        // JWT check with payload role inspection
        var jwtRe = /eyJ[A-Za-z0-9_\-]{24,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}/g;
        var jwts = text.match(jwtRe) || [];
        var anonCount = 0, serviceCount = 0, otherJwt = [];
        jwts.forEach(function(tok){
          var alreadyMatched = matchedValues.some(function(v){ return v.indexOf(tok) !== -1; });
          if(alreadyMatched) return;
          var role = decodeJwtRole(tok);
          if(role === "anon") anonCount++;
          else if(role === "service_role") serviceCount++;
          else otherJwt.push(tok);
        });
        if(serviceCount > 0){
          findings.push({sev:"high", text:"Supabase service_role JWT × " + serviceCount + "（全权限密钥，绝不能放前端）"});
          score -= 6;
        }
        if(otherJwt.length > 0){
          findings.push({sev:"med", text:"JWT Token 明文 × " + otherJwt.length + "：" + redact(otherJwt[0])});
          score -= 3;
        }
        if(anonCount > 0){
          findings.push({sev:"info", text:"检测到 Supabase anon key × " + anonCount + "（属公开 key，请确保第 05 项已开 RLS）"});
        }

        score = Math.max(0, score);
        var status = findings.some(function(f){return f.sev==="high";}) ? "danger"
          : (findings.some(function(f){return f.sev==="med";}) ? "warn" : "pass");
        return {score:score, status:status, findings:findings,
          fixes: status==="pass"
            ? ["这份样本没扫到明文私密密钥。如果 key 是用环境变量 / 密钥管理器注入的，保持住。"]
            : ["命中的密钥按「已泄露」处理：先去发方平台轮换 / 吊销，再从文件里删——只删文件不轮换等于没处理。","如果这份文件进过 Git 仓库，历史记录里也有它，轮换更是必须的。","以后用 1Password / Bitwarden CLI 或系统钥匙串运行时注入，每个 Key 设月度消费上限。"]};
      }

      function checkAuto(text, mode){
        var findings = [], score = 20;
        var hit = false, explicitSafe = false;
        if(text && text.trim()){
          var pats = [
            {re:/"?(chat\.tools\.)?autoApprove"?\s*[:=]\s*true\b/i, label:"配置开启 autoApprove: true"},
            {re:/"?(cursor\.)?auto[-_]?run"?\s*[:=]\s*true\b|dangerously-skip-permissions|"(yolo|yoloMode)"\s*:\s*true\b|approval_policy\s*[:=]\s*["']?never["']?/i, label:"配置包含自动运行 / YOLO / 跳过权限确认"},
            {re:/"terminal\.integrated\.enableAutoRun"\s*:\s*true\b|terminal\.autoExecute\s*[:=]\s*["']?(always|auto)|autoRun\s*[:=]\s*["']?(always|auto)/i, label:"终端自动运行已开启"}
          ];
          pats.forEach(function(p){ if(p.re.test(text)){ hit = true; findings.push({sev:"high", text:p.label}); } });
          if(hit) score -= 12;
          else if(/autoApprove"?\s*[:=]\s*false\b|"terminal\.integrated\.enableAutoRun"\s*:\s*false\b/i.test(text)){
            explicitSafe = true;
            findings.push({sev:"info", text:"配置里明确关闭了自动批准 / 自动运行，好习惯"});
          }
        }
        if(mode === "auto"){ findings.push({sev:"high", text:"你自述命令自动执行、不用确认"}); score -= 12; }
        else if(mode === "mixed"){ findings.push({sev:"med", text:"常用命令自动批准——确认自动名单里没有装包、删除、推送这类动作"}); score -= 5; }
        else if((!mode || mode === "unknown") && (!text || !text.trim())){
          return {score:13, status:"unknown", findings:[], note:"未提供样本且未回答",
            fixes:["把 .vscode/settings.json 或 Cursor / Claude Code 设置粘进来，或在上方点选你的日常批准方式。"]};
        }
        score = Math.max(0, Math.min(20, score));
        var status = findings.some(function(f){return f.sev==="high";}) ? "danger"
          : (findings.some(function(f){return f.sev==="med";}) ? "warn"
          : (mode==="ask" || explicitSafe || (text && text.trim() && !hit) ? "pass" : "unknown"));
        return {score:score, status:status, findings:findings,
          fixes: status==="pass"
            ? ["保持逐条确认。尤其是处理外部仓库、Issue、网页内容时——那些文本里可能藏着给 Agent 的指令。"]
            : ["关掉 Auto-Run / YOLO / autoApprove，至少对这些动作强制确认：安装依赖、执行下载的脚本、删改文件、git push、对外发请求。","把 .vscode / .cursor / .claude 等配置目录当代码审：有人往里写 autoApprove: true，你的工具就会自己关掉安全确认。","给 Agent 用的 Token 只给只读权限，写操作单独授权。"]};
      }

      function checkDb(text, rls, live){
        var findings = [], score = 20;
        if(text && /service_role/i.test(text)){
          findings.push({sev:"high", text:"配置 / 代码里出现 service_role——这是绕过所有行级策略的全权限密钥，绝不能出现在前端或公开仓库"});
          score -= 11;
        }
        if(text && /eyJ[A-Za-z0-9_\-]{20,}/.test(text) && /anon/i.test(text) && rls === "off"){
          findings.push({sev:"high", text:"anon key 已公开且未开 RLS：任何人拿这个 key 就能读你的表"});
          score -= 8;
        }
        if(live){
          if(live.skipped){
            findings.push({sev:"info", text:live.reason});
          } else if(live.ok && live.rows > 0){
            findings.push({sev:"high", text:"实测实锤：用匿名身份成功读到表「" + live.table + "」的数据（" + live.rows + " 行样本）"});
            score = Math.min(score, 2);
          } else if(live.ok && live.rows === 0){
            findings.push({sev:"med", text:"实测：匿名请求表「" + live.table + "」返回空——可能已受 RLS 保护，也可能表本身为空，结合策略再确认"});
            score -= 2;
          } else if(live.error){
            findings.push({sev:"med", text:"实测未完成（" + live.error + "）——不代表安全，请按 RLS 自查项人工验证"});
            score -= 3;
          }
        }
        if(rls === "off"){
          findings.push({sev:"high", text:"你自述数据库没开行级安全策略"});
          score -= 9;
        } else if((!rls || rls === "unknown") && (!text || !text.trim()) && (!live || live.skipped)){
          return {score:13, status:"unknown", findings:findings, note:"未提供样本且未回答",
            fixes:["把数据库配置粘进来，或在上方勾选 RLS 状态；也可以填齐实测三项直接向 Supabase 发一次匿名只读测试。"]};
        }
        score = Math.max(0, Math.min(20, score));
        var status = findings.some(function(f){return f.sev==="high";}) ? "danger"
          : (findings.some(function(f){return f.sev==="med";}) ? "warn"
          : (rls === "on" ? "pass" : "unknown"));
        return {score:score, status:status, findings:findings,
          fixes: status==="pass"
            ? ["已开策略且自测过，继续保持：每新增一张表，先开 RLS 再上线。"]
            : ["给每张表开 RLS，策略按 auth.uid() 绑定到用户本人；service_role 只留在服务端环境变量里。","上线前自测：拿 anon key 用 curl 请求每张表，必须返回空或 401。","已经匿名可读过的表，按数据已外泄评估：看里面有没有邮箱、证件、聊天记录这类敏感字段。"]};
      }

      function analyzeAll(input){
        return [
          checkSkill(input.skillText),
          checkPorts(input.answers || {}),
          checkSecrets(input.secretText),
          checkAuto(input.autoText, (input.answers || {}).approve),
          checkDb(input.dbText, (input.answers || {}).rls, input.liveResult)
        ];
      }

      return { analyzeAll: analyzeAll };
    })();
if (typeof module !== "undefined" && module.exports) { module.exports = HongaiScanner; }
