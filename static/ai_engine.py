"""GPU reel generator adapted from reel(1).ipynb. Run one job per GPU."""
import argparse, asyncio, gc, json, re, subprocess, textwrap
from pathlib import Path


def generate_reel(idea, output_dir):
    import torch
    import edge_tts
    from transformers import AutoTokenizer, AutoModelForCausalLM
    from diffusers import StableDiffusionXLPipeline, StableVideoDiffusionPipeline
    from diffusers.utils import export_to_video
    from PIL import Image, ImageOps
    if not torch.cuda.is_available():
        raise RuntimeError('A CUDA GPU is required')
    root = Path(output_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    def clean():
        gc.collect(); torch.cuda.empty_cache()
    def run(*args):
        subprocess.run(args, cwd=root, check=True)
    def duration(p):
        return float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','default=noprint_wrappers=1:nokey=1',str(p)]))
    tokenizer = AutoTokenizer.from_pretrained('Qwen/Qwen2.5-0.5B-Instruct')
    model = AutoModelForCausalLM.from_pretrained('Qwen/Qwen2.5-0.5B-Instruct',torch_dtype=torch.float16,low_cpu_mem_usage=True).to('cuda')
    messages=[{'role':'system','content':'You are a short cartoon director. Return only valid JSON.'},{'role':'user','content':f'Create a five-scene cartoon about {idea}. Return a JSON object with character (consistent visual description) and scenes (exactly five objects with visual and voiceover strings). Each voiceover must be at most 12 words.'}]
    inputs=tokenizer(tokenizer.apply_chat_template(messages,tokenize=False,add_generation_prompt=True),return_tensors='pt').to('cuda')
    with torch.inference_mode():
        tokens=model.generate(**inputs,max_new_tokens=900,do_sample=False)
    raw=tokenizer.decode(tokens[0][inputs.input_ids.shape[1]:],skip_special_tokens=True)
    try:
        data=json.loads(raw[raw.index('{'):raw.rindex('}')+1]); scenes=data['scenes']; character=data['character']
        if not isinstance(character,str) or len(scenes)!=5 or not all(isinstance(s['visual'],str) and isinstance(s['voiceover'],str) and s['voiceover'].strip() for s in scenes): raise ValueError('Invalid scenes')
    except (ValueError,KeyError,TypeError) as exc:
        raise RuntimeError('Story model returned invalid scene JSON; retry generation') from exc
    del model, tokenizer, inputs, tokens; clean()
    (root/'scenes.json').write_text(json.dumps(data,indent=2),encoding='utf-8')
    pipe=StableDiffusionXLPipeline.from_pretrained('stabilityai/stable-diffusion-xl-base-1.0',torch_dtype=torch.float16,variant='fp16',use_safetensors=True,low_cpu_mem_usage=True).to('cuda')
    pipe.vae.enable_tiling()
    for i,s in enumerate(scenes,1):
        with torch.inference_mode():
            img=pipe(prompt=f'{character}, {s["visual"]}, cinematic 3D animation',negative_prompt='blurry, distorted, low quality, watermark',height=768,width=512,num_inference_steps=25,guidance_scale=7.0,generator=torch.Generator('cuda').manual_seed(42)).images[0]
        img.save(root/f'image_{i}.png'); del img
    del pipe; clean()
    pipe=StableVideoDiffusionPipeline.from_pretrained('stabilityai/stable-video-diffusion-img2vid',torch_dtype=torch.float16,variant='fp16',use_safetensors=True,low_cpu_mem_usage=True)
    pipe.enable_model_cpu_offload(); pipe.unet.enable_forward_chunking()
    for i in range(1,6):
        with Image.open(root/f'image_{i}.png') as img:
            with torch.inference_mode():
                frames=pipe(ImageOps.fit(img.convert('RGB'),(512,512)),height=512,width=512,num_frames=14,num_inference_steps=20,decode_chunk_size=1,motion_bucket_id=127,noise_aug_strength=0.02).frames[0]
        export_to_video(frames,str(root/f'video_{i}.mp4'),fps=7); del frames; clean()
    del pipe; clean()
    async def voices():
        for i,s in enumerate(scenes,1):
            await edge_tts.Communicate(s['voiceover'],voice='en-US-AriaNeural',rate='+5%').save(str(root/f'audio_{i}.mp3'))
    asyncio.run(voices())
    for i,s in enumerate(scenes,1):
        (root/f'caption_{i}.txt').write_text(textwrap.fill(s['voiceover'],42),encoding='utf-8')
        factor=duration(root/f'audio_{i}.mp3')/duration(root/f'video_{i}.mp4')
        vf=f'setpts={factor}*PTS,fps=24,scale=720:1280:force_original_aspect_ratio=decrease,pad=720:1280:(ow-iw)/2:(oh-ih)/2,setsar=1,drawtext=textfile=caption_{i}.txt:expansion=none:fontcolor=white:fontsize=22:borderw=2:x=(w-tw)/2:y=h-180'
        run('ffmpeg','-y','-i',f'video_{i}.mp4','-i',f'audio_{i}.mp3','-vf',vf,'-map','0:v:0','-map','1:a:0','-c:v','libx264','-preset','fast','-pix_fmt','yuv420p','-c:a','aac','-ar','48000','-ac','2','-shortest',f'clip_{i}.mp4')
    (root/'list.txt').write_text(''.join(f"file 'clip_{i}.mp4'\n" for i in range(1,6)))
    run('ffmpeg','-y','-f','concat','-safe','0','-i','list.txt','-c','copy','-movflags','+faststart','final_reel.mp4')
    return root/'final_reel.mp4'

if __name__=='__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('idea'); parser.add_argument('--output',required=True); args=parser.parse_args()
    print(generate_reel(args.idea,args.output))
