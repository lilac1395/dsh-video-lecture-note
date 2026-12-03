import { spawn } from "node:child_process";
import { homedir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { readFileSync } from "node:fs";
import { defineTool } from "@deepseek-ai/dsh-tools";

export const name = "dsh-video-lecture-note";
const root = dirname(fileURLToPath(import.meta.url));
const instructions = readFileSync(join(root, "LECTURE.md"), "utf8");
const string = (description, required = false) => ({type:"string", description, ...(required ? {required:true} : {})});
const job = string("video_prepare 返回的材料编号", true);
const markdown = string("完整讲义 Markdown，使用返回的回看链接及图片相对路径", true);
const tools = {
  prepare: ["获取视频材料；无字幕时可再次调用启用离线转写", {
    url: string("B站或 YouTube 单条视频链接"), media: string("用户提供的本地视频或音频绝对路径"),
    subtitle: string("用户提供的本地 SRT/VTT/ASS 字幕绝对路径"), asr: {type:"boolean",description:"已告知模型下载后使用本地语音转写"},
    refresh: {type:"boolean",description:"忽略已完成材料缓存，重新获取；远程字幕更新时使用"}
  }],
  read: ["按时间顺序分页读取字幕、原话和回看链接", {job, cursor:{type:"number",description:"起始字幕序号，首段为 0"},
    limit:{type:"number",description:"每页字幕条数，默认 65，最多 200"},
    max_chars:{type:"number",description:"每页文本字符预算，默认 4500，最多 16000"}}],
  evidence: ["复查时间点前后十秒的原字幕，核对回看链接是否支持正文", {job,seconds:string("逗号分隔的秒数，最多八个",true)}],
  frames: ["提取关键画面，返回 OCR、图片路径和对应时间", {job, seconds:string("可选，逗号分隔的精确秒数，最多八个"),cursor:{type:"number",description:"自动候选画面分页起点，首段为 0"}}],
  check: ["渲染检查公式语法及图片、链接格式；不能证明数学结论或答案正确", {job, markdown}],
  archive: ["校验并将完整讲义和插图写入本地学习资料库", {job, markdown, topic:string("课程或主题，默认待分类")}]
};
function run(action, args) {
  return new Promise((resolve, reject) => {
    const python = join(homedir(), ".dsh", "video-lecture-runtime", "Scripts", "python.exe");
    const child = spawn(python, ["-X","utf8",join(root,"worker.py"),action], {windowsHide:true});
    let out = "";
    child.stdout.setEncoding("utf8").on("data", data => out += data);
    child.stderr.resume();
    child.on("error", reject);
    child.stdin.on("error", () => {});
    child.on("close", code => {
      try { resolve(JSON.parse(out)); } catch { reject(new Error("视频工具退出，代码 " + code)); }
    });
    child.stdin.end(JSON.stringify(args));
  });
}
export function apply(ctx) {
  ctx.inject(["skills"], ctx => ctx.skills.register({name:"video-lecture-note",description:"从 B站和 YouTube 学习视频生成带图讲义",content:instructions,source:"bundled",path:join(root,"LECTURE.md"),provider:name}));
  ctx.inject(["systemPrompt"], ctx => ctx.effect(() => ctx.systemPrompt.section({name,order:73,interpolate:false,text:"B站和 YouTube 视频讲义请使用 video_* 和 video-lecture-note。"+instructions})));
  ctx.inject(["tools"], ctx => {
    for (const [action,[description, parameters]] of Object.entries(tools)) {
      ctx.tools.register(defineTool({name:"video_"+action, description, parameters, timeoutMs:3600000,
        output:{schema:{type:"json"},render:(_args,value)=>[{type:"text",text:JSON.stringify(value)}]},
        execute:args=>run(action,args)}));
    }
  });
}
